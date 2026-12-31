# Manual de Uso e Integração do `simut-sdk`

**Classificação:** Living · **Versão:** 0.4.0

Este manual orienta desenvolvedores e integradores a conectar um servidor backend (**Ubuntu Server + Tomcat 11 + Java 21 + PostgreSQL**) e um painel web (**React / TypeScript**) aos aparelhos **SIMUT** usando o **`simut-sdk`**. Ele vale para aparelhos com o firmware **simut-pro v3.0.4-pro ou mais novo** e para esse ambiente, o único suportado por enquanto ([escopo de suporte](../README.md#escopo-de-suporte)).

---

## Sumário

1. [Visão geral e arquitetura de integração](#1-visão-geral-e-arquitetura-de-integração)
2. [Pré-requisitos e preparação do aparelho SIMUT](#2-pré-requisitos-e-preparação-do-aparelho-simut)
3. [Instalação e compilação do SDK Java](#3-instalação-e-compilação-do-sdk-java)
4. [Integração no Tomcat 11 + Java 21 (ciclo de vida e concorrência)](#4-integração-no-tomcat-11--java-21-ciclo-de-vida-e-concorrência)
5. [Modelagem no PostgreSQL e Equalização Servidor ↔ Display](#5-modelagem-no-postgresql-e-equalização-servidor--display)
6. [Guia prático de operações do `SimutClient`](#6-guia-prático-de-operações-do-simutclient)
7. [Tratamento de erros e mapeamento para a API do React](#7-tratamento-de-erros-e-mapeamento-para-a-api-do-react)
8. [Desenvolvimento e testes sem placa física (Simulador + OpenAPI)](#8-desenvolvimento-e-testes-sem-placa-física-simulador--openapi)
9. [Validação local de qualidade e checklist de produção](#9-validação-local-de-qualidade-e-checklist-de-produção)

---

## 1. Visão geral e arquitetura de integração

O SIMUT é um microcontrolador (RP2040 / RP2350) com recursos de RAM e rede limitados. Por isso, a arquitetura recomendada coloca **toda a comunicação com o aparelho atrás do backend Java no Tomcat 11**:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/arquitetura-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/arquitetura.svg">
  <img src="images/arquitetura.svg" alt="Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho." width="832">
</picture>

O ambiente suportado de ponta a ponta, com as peças do exemplo: o front chama só o backend, o backend chama cada aparelho pelo SDK e recebe o `POST` dele no webhook, e o PostgreSQL guarda o que o backend lê e grava. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/login-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/login.svg">
  <img src="images/login.svg" alt="Sequência do login do SimutClient no aparelho SIMUT: GET /api/login_init devolve o nonce e o serial, POST /api/login envia o usuário, o SHA-256 da senha e o nonce, o aparelho responde com o cookie SIMUTSESS, as chamadas seguintes mandam Authorization: Bearer, e close() encerra a sessão com GET /logout." width="832">
</picture>

Entre o backend e o aparelho, a primeira conversa é o login: o `SimutClient` pede o `nonce` (o `SimutClient` criado pelo `SimutClientRegistry` confere o serial do uid registrado), envia o SHA-256 da senha e guarda a sessão. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/chamada-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/chamada.svg">
  <img src="images/chamada.svg" alt="Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException." width="832">
</picture>

Depois do login, cada chamada do backend ao aparelho percorre o mesmo caminho: uma de cada vez por aparelho, com prazo para a resposta, e termina em resultado ou em exceção. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/equalizacao-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/equalizacao.svg">
  <img src="images/equalizacao.svg" alt="Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação." width="832">
</picture>

Depois do login e das chamadas, a equalização: o aparelho envia o `POST` com o `X-SIMUT-Cfg`, o backend grava e responde, e o `SimutClient` relê o aparelho só quando o CRC difere do guardado. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

### Por que o React nunca deve falar direto com o SIMUT

1. **Segurança e credenciais:** a conta de serviço do servidor não pode ser exposta no JavaScript do navegador, e o aparelho não precisa de configuração de CORS para o domínio do painel web.
2. **Limite global de 3 sessões por aparelho:** o SIMUT aceita no máximo **3 sessões HTTP simultâneas** no total (somando operadores logados na web nativa e clientes externos), e cada conta possui **apenas 1 sessão ativa** (um novo login derruba o token anterior daquela conta).
3. **Serialização de requisições:** o servidor web embarcado no SIMUT processa uma requisição por vez. Chamadas concorrentes do browser causam timeouts e falhas intermitentes.
4. **Prioridade do display (`503 Display in use`):** quando um operador toca na tela TFT física, o firmware bloqueia escritas remotas por ~5 segundos e responde HTTP `503` com cabeçalho `Retry-After`. O `SimutClient` aguarda e repete automaticamente.
5. **Particularidades do protocolo:** login em 2 passos (`nonce` + SHA-256 em Latin-1), diferença entre HTTP e HTTPS na troca de senha, campo `rejected` retornado dentro de HTTP `200`, espera automática de reboot ao alterar slots/PIN de admin e persistência de nomes em DS18B20 pareados via `/api/calib`.

### O que o `simut-sdk` entrega

- **Contrato OpenAPI 3.1** ([`../openapi/simut-api.yaml`](../openapi/simut-api.yaml)): 21 operações (20 em `paths` e o webhook `alarmLineEvent`) e 65 schemas nomeados, validados contra JSON Schema 2020-12.
- **Simulador local** ([`../simulator/README.md`](../simulator/README.md)): servidor em Python 3 stdlib (zero dependências externas) + Docker Compose com dois aparelhos virtuais e rotas `/_sim/*` para injeção de falhas e simulação do display.
- **SDK Java sem dependências** ([`../java/README.md`](../java/README.md)): `simut-sdk-0.4.0.jar`, compilado com `--release 17` usando apenas `java.net.http.HttpClient` e parser/escritor JSON RFC 8259 próprios.

---

## 2. Pré-requisitos e preparação do aparelho SIMUT

### Ambiente suportado

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/arquitetura-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/arquitetura.svg">
  <img src="images/arquitetura.svg" alt="Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho." width="832">
</picture>

O ambiente suportado, com as versões que o repositório declara: o servidor, o front, o firmware e o SDK. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

- **Aparelho:** firmware simut-pro **v3.0.4-pro ou mais novo**, na Pico W ou na Pico 2 W. Firmware anterior não é suportado. Confira a versão de cada aparelho com `client.getStatus().version()` (o campo `sys.ver` de `/api/status`), que devolve, por exemplo, `3.0.4-pro`. As versões testadas com cada versão do SDK estão na [tabela de compatibilidade](../README.md#escopo-de-suporte).
- **Servidor:** Ubuntu Server, Java 21, Apache Tomcat 11 e PostgreSQL. Verificados em 2026-12-09 pelo [exemplo](../examples/tomcat11-postgresql/README.md): Tomcat 11.0.30, JDK 21.0.13.1, PostgreSQL 16.16 e 18.7. O SDK compila para Java 17 e as suítes dele passam também nos runtimes 17 e 25, mas o ambiente suportado é o Java 21.
- **Frontend:** Node.js 20+ (React / TypeScript), que só fala com o backend; os tipos do exemplo foram conferidos com o `tsc` 5.9.
- **Ferramentas:** Maven 3.9 (verificado com o 3.9.16; o `apt` do Ubuntu 26.04 traz o 3.9.12) e, para o CI local do SDK, Python 3.10+ e um JDK 21.

Outros ambientes podem vir em versões futuras do SDK; até lá, só este é testado.

### A conta de serviço no SIMUT

O Tomcat entra nos aparelhos com uma conta só dele, nunca com a conta pessoal de um técnico nem com a conta `admin` compartilhada. Como essa conta nasce depende do firmware.

**Na v3.1.0-pro e nas mais novas, a conta `server` já vem no aparelho.** Todo aparelho tem uma conta chamada `server`, com a máscara `7433` (`RECOMMENDED_SERVICE_ACCOUNT`) e sem PIN de painel. Ninguém a apaga nem lhe dá PIN, e nenhuma outra conta pode se chamar `server`, em qualquer combinação de maiúsculas e minúsculas. A senha de fábrica é aleatória e ninguém a conhece: quem entrega a primeira é um administrador. A exceção é um aparelho com as 32 contas ocupadas: nele a `server` não é criada, e `listUsers()` não a mostra; apague uma conta e reinicie o aparelho para ela nascer.

1. O administrador abre a página **Usuários** do aparelho, toca em **Reset** na linha da `server` e aplica. O aparelho mostra uma vez uma senha de uso único de 8 caracteres. Pelo SDK, com a conta `admin`, é `resetUserPassword(id)`, com o `id` da `server` lido em `listUsers()`.
2. Para renomear sensores ao vivo (`renameSensorsLive`), a `server` precisa também de **Calibração** (`CALIB`). Na mesma linha, o administrador toca em **Editar permissões**, marca **Calibração** e aplica: a máscara passa a `7945` (`SERVICE_ACCOUNT_WITH_CALIB`). Só um administrador muda as permissões da `server`. Pelo SDK, com a conta `admin`, é `setUserPermissions(id, SimutPermissions.SERVICE_ACCOUNT_WITH_CALIB)`.
3. O servidor entra como `server` com a senha de uso único. A troca é obrigatória: o `login()` devolve `false`, e `changeForcedPassword(senhaNova)` a conclui. A troca também pode ser feita na página do aparelho, entrando como `server`. Guarde a senha nova na hora, porque o aparelho guarda só o resumo dela.

O login compara o nome exatamente: a conta criada pelo aparelho entra como `server`, em minúsculas. Só um administrador, ou a própria `server`, reseta a senha dela; outra conta com `USER_MGR` recebe `users.id`.

**Na v3.0.4-pro, crie a conta à mão, com o nome `server`.** Com a conta `admin`, crie no aparelho uma conta chamada `server` com uma das máscaras da tabela. Troque a senha temporária na hora, com `changeForcedPassword` ou pela página do aparelho, antes de pôr a conta em operação no Tomcat. O nome importa: quando o aparelho for atualizado para a v3.1.0-pro, uma conta `server` criada à mão vira a conta fixa dele e fica com a senha e as permissões que tinha. Ela perde só o PIN de painel, que a conta de serviço não usa.

| Perfil | Constante Java (`SimutPermissions`) | Valor decimal / hex | Quando usar |
|---|---|---|---|
| **Conta de serviço completa (recomendada)** | `SimutPermissions.SERVICE_ACCOUNT_WITH_CALIB` | `7945` (`0x1F09`) | Integração completa, **incluindo renomeação ao vivo de sensores DS18B20 pareados** via `POST /api/calib` sem reboot |
| Conta de serviço sem calibração | `SimutPermissions.RECOMMENDED_SERVICE_ACCOUNT` | `7433` (`0x1D09`) | Mesmo conjunto de leitura, usuários, alarmes e manutenção, sem `CALIB` (não permite `renameSensorsLive`) |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/login-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/login.svg">
  <img src="images/login.svg" alt="Sequência do login do SimutClient no aparelho SIMUT: GET /api/login_init devolve o nonce e o serial, POST /api/login envia o usuário, o SHA-256 da senha e o nonce, o aparelho responde com o cookie SIMUTSESS, as chamadas seguintes mandam Authorization: Bearer, e close() encerra a sessão com GET /logout." width="832">
</picture>

O login do `SimutClient` no aparelho: o `nonce` e o serial, o SHA-256 da senha, a sessão `SIMUTSESS` e o logout. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

A máscara `7945` (`SERVICE_ACCOUNT_WITH_CALIB`) combina exatamente os bits necessários ao servidor:

- `DASHBOARD` (`0x0001`) + `SYS_CONFIG` (`0x0008`) — leitura de `/api/status`, `/api/sensors`, `/api/config`
- `USER_MGR` (`0x0100`) — criação, edição, reset de senha, PIN e remoção de usuários
- `CALIB` (`0x0200`) — leitura e escrita em `/api/calib`, incluindo `renameSensorsLive` para DS18B20 pareados
- `ALARM_LIMITS` (`0x0400`) + `ALARM_BLOCK` (`0x0800`) + `MAINT` (`0x1000`) — limites de alarme, bloqueio de alarme e janela de manutenção

> **Regra de subconjunto de permissões:** no SIMUT, uma conta só pode criar usuários ou alterar permissões com bits que ela própria possua (`SimutPermissions.isSubset(permsSolicitadas, permsDaContaDeServico)`). Se a conta de serviço não tiver `FILE_READ` (`0x0020`), por exemplo, ela não conseguirá criar um usuário com `FILE_READ`. Ao mudar as permissões de uma conta com `setUserPermissions` (v3.1.0-pro), tirar bits é livre e acrescentar segue a mesma regra; só um administrador acrescenta bits que não tem.

### HTTP vs. HTTPS

O `SimutClient` adapta automaticamente o formato da senha de acordo com `SimutConfig.isHttps()`:

- **`POST /api/login` (HTTP e HTTPS):** envia sempre `pass` = `SHA-256` hexadecimal em minúsculas dos bytes **ISO-8859-1 (Latin-1)** da senha e o `nonce` de `GET /api/login_init` em **campos separados** do formulário. O `nonce` **não** entra no hash (não há HMAC): em HTTP puro, quem capturar o tráfego pode reutilizar o hash para logar com um `nonce` novo. Use **HTTPS** ou VLAN isolada (ver [`SECURITY.md`](../SECURITY.md)). Caracteres acima de `U+00FF` (como emojis) são rejeitados antes do envio.
- **`POST /api/force_chpass` e `POST /api/login_chpass`:**
  - Em **HTTP** (`SimutConfig.http(...)`): envia `SHA-256` hex Latin-1. Como o firmware só recebe o hash, ele não consegue aplicar a política de força; por isso o **SDK valida a nova senha no cliente** (mínimo 8 caracteres, ao menos 1 letra e 1 dígito ASCII, todos `<= U+00FF` e, por regra do SDK, sem caracteres de controle, que nenhum teclado digita, e sem 64 caracteres nem 64 bytes em UTF-8, o tamanho de um SHA-256 em hexadecimal, que o aparelho lê como o próprio resumo) e lança `IllegalArgumentException` antes de qualquer requisição.
  - Em **HTTPS** (`SimutConfig.https(...)`): envia texto puro UTF-8 (a política do firmware, `passwordPolicyOk`, exige no mínimo 8 caracteres, pelo menos 1 letra e 1 dígito ASCII, e todos os caracteres `<= U+00FF`). O SDK aplica a mesma validação antes de enviar, porque no `/api/login_chpass` uma senha recusada pelo firmware ainda custa a penalidade exponencial de bloqueio do IP. Acentos (`U+0080..U+00FF`) funcionam: o firmware decodifica o UTF-8 recebido de volta para um byte Latin-1 por caractere antes do hash (`StorageManager::sha256Hex`), então o hash gravado é o mesmo que o login seguinte envia. (Conferido no código-fonte do firmware `v3.0.4-pro` e, por HTTPS, numa Pico W em 2026-12-09: a troca forçada para `senhã123`, a troca voluntária de `senhã123` para `çãoéü456x` e o login com cada uma funcionaram. Detalhes em [`VERIFICATION.md`](VERIFICATION.md).)

### Relógio e calibração ao vivo

O endpoint `POST /api/calib` (usado por `renameSensorsLive`) exige que o aparelho esteja com o relógio válido (`ntpSynced == true` ou hora ajustada manualmente no boot) e impõe um intervalo mínimo de **5 segundos** entre gravações consecutivas. A renomeação e as alterações de curvas ou referências exigem relógio válido.

**A partir da v3.4.0-pro**, um sensor sem cadastro completo em `/calib.csv` deixa de medir. Verifique `calibrationBlocked()` no resumo ou no detalhe. O bloqueio independe de erro de hardware. A conta com `CALIB` pode consultar `client.getCalibration()` mesmo sem NTP. Prefira restaurar os dados originais quando houver correções específicas. O aparelho recarrega um arquivo de calibração aceito sem reiniciar.

Quando o modo padrão for adequado, `client.enableDefaultCalibration(slot)` cadastra o sensor bloqueado sem exigir NTP e sem enviar pontos. O aparelho também cadastra automaticamente sensores novos ou com tipo, nome ou identificador alterado ao salvar os slots. Confira as leituras antes de retomar a operação. Veja o [exemplo Java em desenvolvimento](../java/README.md#calibração-na-v340-pro-e-na-v341-pro).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/chamada-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/chamada.svg">
  <img src="images/chamada.svg" alt="Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException." width="832">
</picture>

Sem o relógio válido, uma renomeação via `/api/calib` responde `503` sem `Retry-After`: o `SimutClient` não espera e lança `SimutApiException`. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

---

## 3. Instalação e compilação do SDK Java

### Opção A: Maven Central (recomendada)

Use a seguinte dependência no `pom.xml` do backend (WAR para Tomcat 11).

```xml
<dependency>
    <groupId>io.github.angelointj</groupId>
    <artifactId>simut-sdk</artifactId>
    <version>0.4.0</version>
</dependency>
```

O Maven baixa o JAR do Maven Central, também no CI da empresa, e o põe no `WEB-INF/lib` do WAR. O SDK não tem dependências. A [release no GitHub](https://github.com/angeloINTJ/simut-sdk/releases) traz o mesmo JAR, as fontes, o Javadoc, a assinatura de cada um e o `SHA256SUMS`; o [`SECURITY.md`](../SECURITY.md#conferir-o-que-você-baixou) mostra como conferi-los.

### Opção B: Compilar a partir do código

Para auditar o SDK ou testar uma mudança ainda não publicada, compile e instale a partir da raiz do repositório `simut-sdk`:

```bash
mvn -f java/pom.xml install
```

O `install` grava o JAR no repositório Maven local (`~/.m2`), que o Maven consulta antes do Central; para voltar ao JAR publicado, apague `~/.m2/repository/io/github/angelointj/simut-sdk/`. Só `mvn -f java/pom.xml package` gera o JAR em `java/target/` sem instalar.

O Maven precisa de um JDK completo, com `javac`: o do ambiente suportado é o 21 (no Ubuntu, `sudo apt install openjdk-21-jdk`), e o 17 também compila. Numa máquina cujo `java` padrão é só um JRE (por exemplo `openjdk-25-jre`), o build para com `release version 17 not supported`; aponte `JAVA_HOME` para o JDK: `JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64 mvn -f java/pom.xml package`. O `pom.xml` compila com `-Xlint:all -Werror`, as mesmas flags da Opção C.

### Opção C: Sem Maven (via `build_and_test.sh`)

```bash
bash java/build_and_test.sh
```

O script compila os fontes com `javac --release 17 -Xlint:all -Werror`, empacota `java/target/simut-sdk-0.4.0.jar` sem dependências externas e executa os testes unitários/fuzz e de integração contra o simulador local.

Para deploy manual sem Maven, copie `java/target/simut-sdk-0.4.0.jar` diretamente para `WEB-INF/lib/` do seu aplicativo no Tomcat 11.

---

## 4. Integração no Tomcat 11 + Java 21 (ciclo de vida e concorrência)

### Regra de ouro: um `SimutClient` por aparelho físico

**Nunca** instancie `new SimutClient(...)` dentro de um controller/servlet a cada requisição vinda do React:
- Se duas requisições simultâneas criarem dois clientes para a mesma conta `server`, a segunda derruba o token da primeira.
- Um `SimutClient` não fechado de **contas diferentes** (ou com operadores na interface web) acumula sessões até atingir o limite de 3 sessões do aparelho; na mesma conta `server`, um login novo derruba a sessão anterior e desperdiça logins a cada pedido.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/arquitetura-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/arquitetura.svg">
  <img src="images/arquitetura.svg" alt="Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho." width="832">
</picture>

Onde a regra vale: o `SimutClientRegistry` guarda um `SimutClient` por aparelho, o `SimutBootstrap` o cria ao subir a aplicação, e cada chamada ao aparelho espera a anterior. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

Em vez disso, mantenha **um único `SimutClientRegistry`** no ciclo de vida da aplicação Tomcat, inicializado com **Virtual Threads do Java 21** (`Executors.newVirtualThreadPerTaskExecutor()`). O trecho abaixo mostra o essencial; um backend completo, que lê os aparelhos do PostgreSQL, recebe os webhooks e serve a API do React, está em [`examples/tomcat11-postgresql/`](../examples/tomcat11-postgresql/README.md), provado ponta a ponta no Tomcat 11:

```java
package com.suaempresa.simut.web;

import io.github.angelointj.simut.SimutClientRegistry;
import io.github.angelointj.simut.model.SimutConfig;
import jakarta.servlet.ServletContext;
import jakarta.servlet.ServletContextEvent;
import jakarta.servlet.ServletContextListener;
import jakarta.servlet.annotation.WebListener;
import java.time.Duration;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

@WebListener
public class SimutLifecycleListener implements ServletContextListener {

    public static final String ATTR_REGISTRY = "simutClientRegistry";

    // O registry não é dono de um executor recebido no construtor: quem o cria encerra.
    private ExecutorService executor;

    @Override
    public void contextInitialized(ServletContextEvent sce) {
        // Java 21 Virtual Threads: ideal para I/O bloqueante com muitos aparelhos
        executor = Executors.newVirtualThreadPerTaskExecutor();
        SimutClientRegistry registry = new SimutClientRegistry(executor);
        // O padrão é sem intervalo: sem esta linha, cada POST forjado com um CRC novo vira uma coleta (SECURITY.md, item 4).
        registry.setSyncCooldown(Duration.ofSeconds(5));

        // A conta de serviço criada nos aparelhos (no simulador, servidor / servidor1234), sem valor padrão:
        // faltando uma variável, o deploy falha dizendo qual.
        String serviceUser = System.getenv("SIMUT_SERVICE_USER");
        String servicePass = System.getenv("SIMUT_SERVICE_PASSWORD");
        if (serviceUser == null || serviceUser.isBlank() || servicePass == null || servicePass.isBlank()) {
            throw new IllegalStateException("Defina SIMUT_SERVICE_USER e SIMUT_SERVICE_PASSWORD no ambiente do Tomcat");
        }

        // Em produção, carregue a lista de aparelhos da tabela simut_devices do PostgreSQL
        registry.register(
            "A1B2C3D4E5F60718",
            SimutConfig.http("192.168.3.33", 8080, serviceUser, servicePass)
        );

        ServletContext ctx = sce.getServletContext();
        ctx.setAttribute(ATTR_REGISTRY, registry);
    }

    @Override
    public void contextDestroyed(ServletContextEvent sce) {
        Object attr = sce.getServletContext().getAttribute(ATTR_REGISTRY);
        if (attr instanceof SimutClientRegistry registry) {
            // Faz logout limpo em todos os aparelhos (libera slots de sessão)
            registry.close();
        }
        if (executor != null) {
            // close() só encerra o executor que o próprio registry criou (construtor sem argumentos);
            // o HttpClient que ele criou, ele fecha (Java 21), e a thread dele não sobrevive ao undeploy
            executor.shutdown();
        }
    }
}
```

### O que o `SimutClient` e o `SimutClientRegistry` fazem internamente por você

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/login-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/login.svg">
  <img src="images/login.svg" alt="Sequência do login do SimutClient no aparelho SIMUT: GET /api/login_init devolve o nonce e o serial, POST /api/login envia o usuário, o SHA-256 da senha e o nonce, o aparelho responde com o cookie SIMUTSESS, as chamadas seguintes mandam Authorization: Bearer, e close() encerra a sessão com GET /logout." width="832">
</picture>

O que o `SimutClient` faz sozinho antes de qualquer outra chamada: o login sob demanda, a sessão nas chamadas seguintes e o logout no `close()`. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/chamada-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/chamada.svg">
  <img src="images/chamada.svg" alt="Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException." width="832">
</picture>

O que o `SimutClient` faz em cada chamada, além do login: a trava do aparelho, o novo login quando a sessão é recusada, a espera do `Retry-After` e a exceção em que cada status termina. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/equalizacao-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/equalizacao.svg">
  <img src="images/equalizacao.svg" alt="Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação." width="832">
</picture>

O que acontece quando o `X-SIMUT-Cfg` difere do CRC guardado: o webhook chama `syncIfConfigChangedAsync`, e o `SimutClientRegistry` lê o aparelho fora da thread do pedido, no executor de threads virtuais, com o `SimutClient` e `fetchSnapshot()` sob a trava. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

- **`HttpClient` compartilhado:** o `SimutClientRegistry` cria e compartilha **uma única instância de `java.net.http.HttpClient`** entre todos os aparelhos registrados, evitando abrir centenas de threads `SelectorManager`. Para aparelhos HTTPS com CA interna/certificado próprio, passe um `HttpClient` com `SSLContext` customizado:
  ```java
  ExecutorService executor = Executors.newVirtualThreadPerTaskExecutor();
  HttpClient customHttp = HttpClient.newBuilder()
      .version(HttpClient.Version.HTTP_1_1)
      .sslContext(seuSslContext)
      .connectTimeout(Duration.ofSeconds(10))
      .build();
  SimutClientRegistry registry = new SimutClientRegistry(
      executor,
      customHttp
  );
  ```
  Um `ExecutorService` e um `HttpClient` passados no construtor continuam seus: no `contextDestroyed`, depois de `registry.close()`, feche-os com `executor.shutdown()` e `customHttp.close()` (Java 21), senão as threads deles sobrevivem ao undeploy. O `registry.close()` só fecha o `executor` e o `HttpClient` que o próprio registry criou.

  Cada placa gera o próprio certificado autoassinado. Confie só nele, nunca num `TrustManager` que aceita tudo:
  ```java
  static SSLContext contextoQueConfiaSoNosAparelhos(Path pem) throws Exception {
      KeyStore confiaveis = KeyStore.getInstance(KeyStore.getDefaultType());
      confiaveis.load(null, null);
      int n = 0;
      try (InputStream in = Files.newInputStream(pem)) {
          for (Certificate c : CertificateFactory.getInstance("X.509").generateCertificates(in)) {
              confiaveis.setCertificateEntry("simut-" + n++, c);
          }
      }
      TrustManagerFactory tmf = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
      tmf.init(confiaveis);
      SSLContext ctx = SSLContext.getInstance("TLS");
      ctx.init(null, tmf.getTrustManagers(), null);
      return ctx;
  }
  ```
  Ponha num mesmo arquivo PEM os certificados de todos os aparelhos. Cada certificado precisa trazer, no `subjectAltName`, o endereço que o servidor usa para falar com a placa (por exemplo `IP:192.168.3.24`): o JDK confere o host contra ele e, sem isso, recusa a conexão com `No subject alternative names`. Foi assim que a bancada de 2026-12-09 rodou por HTTPS ([VERIFICATION, passo 5](VERIFICATION.md#como-repetir-esta-bancada)). Não ligue `followRedirects` nesse `HttpClient`: um redirecionamento levaria o hash da senha a outro host.
- **Serialização por aparelho:** um `ReentrantLock` interno garante que apenas uma chamada por vez fale com aquele microcontrolador, mesmo que várias virtual threads do Tomcat atendam requisições do React em paralelo. As outras chamadas para o mesmo aparelho esperam a vez, e com o aparelho fora do ar cada uma espera o próprio `requestTimeout`: um painel que insiste num aparelho fora do ar ocupa uma thread por pedido enquanto isso. O exemplo Tomcat responde `429` a um segundo `PUT` para o aparelho que já tem um em andamento.
- **Escala medida (2026-12-10, aparelhos falsos em loopback, 16 núcleos, JDK 21.0.13.1):** 1.000 coletas simultâneas terminaram em 1,55 s com `Executors.newVirtualThreadPerTaskExecutor()`, usando 78 threads do SDK, e em 2,46 s com o executor padrão do construtor sem argumentos, que abre uma thread por coleta (1.551 threads). Um aparelho registrado e parado ocupa cerca de 1 KB, e nenhum aparelho recebeu mais de uma requisição por vez. Não foram medidos a latência de uma placa de verdade, o TLS e o PostgreSQL: o exemplo usa um pool de 8 conexões, que define quantas gravações correm juntas.
- **Resposta com prazo e tamanho:** o `requestTimeout` vale para a resposta inteira, cabeçalhos e corpo: um aparelho que para no meio da resposta não prende a chamada, nem a fila daquele aparelho, além desse prazo, e a chamada falha com `SimutException` cuja causa é uma `HttpTimeoutException`. Uma resposta acima de 256 KiB é recusada sem ser lida inteira (as respostas reais têm poucos KiB): um aparelho com defeito, ou alguém respondendo no endereço dele, não esgota a memória do Tomcat. As mensagens das exceções trazem no máximo 200 caracteres do que o aparelho mandou, com os caracteres de controle trocados por `?`, porque elas vão para o log; o corpo inteiro fica em `SimutApiException.getResponseBody()`.
- **Um servidor por conta de serviço:** o aparelho mantém uma sessão por conta, e um login novo derruba a anterior. Dois nós do Tomcat com a mesma conta derrubam a sessão um do outro a cada chamada, e cada relogin custa o hash da senha na placa. Para mais de um nó, crie uma conta de serviço por nó, lembrando o limite de 3 sessões por aparelho, ou deixe um nó só falar com os aparelhos.
- **Re-login automático:** se a sessão expirar (timeout de 15 minutos de inatividade no aparelho) ou retornar HTTP `401`, o cliente renova o token e repete a operação de forma transparente.
- **Retry em `503 Display in use`:** se o usuário estiver tocando no display TFT, o cliente lê o cabeçalho `Retry-After` (limitado a 60 s), aguarda segurando o lock daquela placa e tenta novamente até `config.maxBusyRetries()` (padrão: `3`). Um `503` **sem** `Retry-After` é condição duradoura (ex.: `NTP not synced` em `/api/calib`): não é repetido e vira `SimutApiException`.
- **Autenticação por Bearer pura:** envia exclusivamente `Authorization: Bearer <token>`, evitando cookies (no firmware do SIMUT, um cookie válido tem precedência sobre o cabeçalho `Bearer`).
- **Undeploy com aparelhos fora do ar:** `registry.close()` fecha os clientes em paralelo e espera no máximo um prazo de logout, 3 s (ou o `requestTimeout`, se for menor), mais 2 s, qualquer que seja o número de aparelhos. Medido em 2026-12-10: com 50 aparelhos que não respondiam ao logout, o `close()` levou 3,0 s; um por vez, como antes, levava 500 s. Um logout que não chega custa só a sessão, que o aparelho derruba sozinho depois de 15 minutos parada.
- **Identidade do aparelho:** o `SimutClientRegistry` registra cada cliente com o uid do aparelho, e o cliente confere o `serial` que o `GET /api/login_init` anuncia antes de mandar o hash da senha. Se o endereço passou a ser de outra placa (um IP do DHCP que mudou de dono, uma placa trocada), o login falha com `SimutException` citando os dois seriais, e nada daquela placa é gravado como se fosse do uid cadastrado. Isso não impede quem responde com o serial esperado de propósito: contra isso, HTTPS com o certificado do aparelho fixado.

---

## 5. Modelagem no PostgreSQL e Equalização Servidor ↔ Display

Um operador pode alterar o nome de um sensor, um limite de alarme ou um usuário **diretamente no display TFT** do aparelho sem passar pelo backend Tomcat. O mecanismo oficial para manter o PostgreSQL equalizado com o aparelho é o cabeçalho **`X-SIMUT-Cfg`** combinado com `SimutClientRegistry.syncIfConfigChangedAsync(...)`.

### Esquema SQL sugerido para o PostgreSQL

```sql
CREATE TABLE simut_devices (
    uid               VARCHAR(32) PRIMARY KEY,
    host              VARCHAR(255) NOT NULL,
    port              INTEGER NOT NULL DEFAULT 80,
    use_https         BOOLEAN NOT NULL DEFAULT FALSE,
    cfg_crc           CHAR(8),          -- CRC-32 vindo de X-SIMUT-Cfg / status.cfgCrc()
    firmware_version  VARCHAR(32),
    last_sync_at      TIMESTAMPTZ
);

CREATE TABLE simut_sensors (
    device_uid        VARCHAR(32) NOT NULL REFERENCES simut_devices(uid) ON DELETE CASCADE,
    slot              INTEGER NOT NULL,
    active            BOOLEAN NOT NULL,
    type_code         INTEGER NOT NULL,
    type_name         VARCHAR(32) NOT NULL,
    hw_id             VARCHAR(64) NOT NULL,  -- chave estável para séries históricas!
    rom               VARCHAR(32),
    friendly_name     VARCHAR(64) NOT NULL,
    alarms_active     BOOLEAN NOT NULL DEFAULT TRUE,
    maint_rem_sec     INTEGER NOT NULL DEFAULT 0,
    limits_json       JSONB NOT NULL,        -- temp/hum/press/lux min e max
    PRIMARY KEY (device_uid, slot)
);

CREATE TABLE simut_users (
    device_uid        VARCHAR(32) NOT NULL REFERENCES simut_devices(uid) ON DELETE CASCADE,
    simut_user_id     INTEGER NOT NULL,
    username          VARCHAR(64) NOT NULL,
    perms_mask        INTEGER NOT NULL,
    has_pin           BOOLEAN,               -- NULL em firmwares sem display (alpha/air)
    PRIMARY KEY (device_uid, simut_user_id)
);
```

### Fluxo de equalização via `X-SIMUT-Cfg`

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/arquitetura-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/arquitetura.svg">
  <img src="images/arquitetura.svg" alt="Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho." width="832">
</picture>

As duas direções entre o backend e o aparelho: o aparelho envia o `POST` com `X-SIMUT-Uid` e `X-SIMUT-Cfg` ao webhook, e o backend chama o aparelho pelo SDK, uma chamada por vez. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/login-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/login.svg">
  <img src="images/login.svg" alt="Sequência do login do SimutClient no aparelho SIMUT: GET /api/login_init devolve o nonce e o serial, POST /api/login envia o usuário, o SHA-256 da senha e o nonce, o aparelho responde com o cookie SIMUTSESS, as chamadas seguintes mandam Authorization: Bearer, e close() encerra a sessão com GET /logout." width="832">
</picture>

Antes de ler ou corrigir a configuração que o `X-SIMUT-Cfg` apontou como diferente, o `SimutClient` entra no aparelho com a conta de serviço. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/chamada-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/chamada.svg">
  <img src="images/chamada.svg" alt="Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException." width="832">
</picture>

Cada leitura ou correção da equalização é uma chamada deste caminho: uma de cada vez por aparelho, com a sessão renovada quando o aparelho a recusa. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/equalizacao-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/equalizacao.svg">
  <img src="images/equalizacao.svg" alt="Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação." width="832">
</picture>

O fluxo inteiro, do `POST` ao PostgreSQL: as recusas do webhook, a gravação, a resposta, que não espera a releitura, a comparação do `X-SIMUT-Cfg` com o CRC guardado, a releitura pelo SDK e o estado gravado numa transação. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

Todo POST de telemetria ou de alarme que o SIMUT envia ao seu servidor leva quatro cabeçalhos de identidade, que o corpo não repete: `X-SIMUT-Uid` (número de série da placa, a chave do aparelho), `X-SIMUT-Ver` (versão do firmware), `X-SIMUT-Env` (variante do firmware) e `X-SIMUT-Cfg`, o CRC-32 da configuração ativa em 8 dígitos hexadecimais maiúsculos (ex.: `1A2B3C4D`). O SDK compara CRCs sem distinguir maiúsculas de minúsculas.

No servlet/endpoint receptor de telemetria no Tomcat:

```java
String uid = request.getHeader("X-SIMUT-Uid"); // o corpo não traz o uid
String incomingCfgCrc = request.getHeader("X-SIMUT-Cfg");
String lastKnownCfgCrc = deviceRepository.findCfgCrc(uid);

// Só dispara GET /api/status + /api/config + /api/sensors + /api/alarms + /api/users
// quando o CRC mudar (edição feita no display físico ou por outro cliente).
// Chamadas para o mesmo uid com o MESMO CRC enquanto uma coleta está em andamento
// recebem o mesmo future; um CRC DIFERENTE agenda uma única coleta de seguimento,
// que roda quando a atual termina (ela pode ter lido a placa antes da mudança).
registry.syncIfConfigChangedAsync(uid, incomingCfgCrc, lastKnownCfgCrc, snapshot -> {
    // Grave como conhecido o CRC do que foi lido, snapshot.status().cfgCrc(),
    // e não o incomingCfgCrc: o snapshot é o estado que o banco passa a ter.
    deviceRepository.saveFullSnapshot(uid, snapshot);
});
```

> **Segurança do endpoint de webhook/telemetria:** o SIMUT não assina criptograficamente os POSTs que envia, mas quando `t_key` está preenchida ele envia a chave em cada POST das duas linhas (`Authorization: Bearer <t_key>`, ou o cabeçalho `Nome: valor` quando `t_key` contém `:`). Sem `t_key` ou em HTTP puro, `X-SIMUT-Uid` e `X-SIMUT-Cfg` podem ser forjados por quem alcançar o endpoint, e cada CRC diferente dispara login + 5 requisições na placa (que aceita só 3 sessões). Recomendações:
> 1. Configure `t_key` no aparelho e valide o cabeçalho no servidor em tempo constante (`MessageDigest.isEqual`) sobre HTTPS.
> 2. Restrinja o endpoint por **allowlist de IP/VLAN** dos aparelhos (no firewall ou num `Filter` do Tomcat) e confira se o IP de origem bate com o cadastrado para aquele `uid`.
> 3. Configure um intervalo mínimo por aparelho: `registry.setSyncCooldown(Duration.ofSeconds(5))` (ou o construtor `SimutClientRegistry(executor, httpClient, cooldown)`). Dentro da janela, a chamada devolve `false` sem tocar na placa. **Não grave o `incomingCfgCrc` como conhecido quando o retorno for `false`:** com o banco ainda no CRC antigo, o próximo POST após a janela dispara a equalização normalmente; gravar o CRC novo faria todo POST seguinte parecer equalizado e a alteração se perderia.
> 4. UID desconhecido não lança exceção síncrona: quando `incomingCfgCrc` difere de `lastKnownCfgCrc` (e não é nulo), o `CompletableFuture` retornado falha com `SimutException`. Quando `incomingCfgCrc` é nulo ou igual a `lastKnownCfgCrc`, a chamada devolve `false` sem buscar o cliente.

O `DeviceSnapshot` recebido no callback contém, de forma atômica e consistente:
- `snapshot.status()` (`DeviceStatus` — inclui `cfgCrc`, `uid`, `version`, `ntpSynced`, leituras ao vivo)
- `snapshot.pinPolicy()` (`PinPolicy` — `minLen`, `maxLen`, `keypad`, `alphabet`)
- `snapshot.sensors()` (`List<SimutSensor>` — slots, `hwId`, `rom`, `name`, `alarmsActive`, `limits`, `maintRemainingSec`)
- `snapshot.users()` (`List<SimutUser>` — `id`, `name`, `perms`, `hasPin`)

### A 2ª linha do webhook de alarme (`alarmLineEvent`)

Com a 2ª linha habilitada no aparelho, cada disparo, normalização e falha de sensor vira um evento, assim como o que o operador faz no display (mudança de limite, bloqueio e silêncio do alarme) e a abertura e o fim de cada janela de manutenção, venha ela do display, da API ou do prazo. Uma mudança de limite ou de bloqueio feita pela API não vira evento: quem a fez já sabe, e o `X-SIMUT-Cfg` muda do mesmo jeito. Os eventos vão por POST ao caminho de alarme configurado (ou ao de telemetria seguido de `/alarm`). No formato padrão, o corpo é um array JSON de objetos do schema `AlarmLineEvent` (webhook `alarmLineEvent` em [`../openapi/simut-api.yaml`](../openapi/simut-api.yaml)): `ts` (epoch em segundos), `id` (prefixo do canal mais o `hwId`, ex.: `tSTM0001`), `seq` (sequência que recomeça a cada boot) e, conforme o evento, `val`, `alarm`, `err`, `maint`, `lo`, `hi`, `until` e `user`:

```json
[{"ts":1765300000,"id":"tSTM0001","val":25.30,"alarm":"alarm","seq":1},
 {"ts":1765300060,"id":"tSTM0001","alarm":"alarm_lim","lo":10.00,"hi":30.00,"user":"operador","seq":2}]
```

Cada linha sai de um template configurável no aparelho; o padrão gera esses objetos.

Ao receber esse webhook no Tomcat:
1. Registre o evento no PostgreSQL e responda `2xx` em menos de 4 s. Só `2xx` esvazia a fila do aparelho; outro status, ou uma resposta mais lenta, faz ele reenviar o lote (depois de 15 s, 30 s e 60 s). O reenvio repete `ts` e `seq`: use os dois, com o aparelho, como chave, para o evento não entrar duas vezes.
2. Notifique o frontend React (WebSocket, SSE ou consulta periódica).
3. Verifique `X-SIMUT-Cfg` na mesma requisição para detectar se alguém também alterou limites ou ativou manutenção no display físico.

### O corpo da telemetria

No modo JSON, o padrão, o corpo do POST de telemetria é um array JSON com um objeto por registro do histórico: `ts` (epoch em segundos) e um campo por canal lido, com o prefixo da grandeza (`t` temperatura, `u` umidade, `p` pressão, `l` luminosidade) seguido do `hwId` do sensor. Um slot sem `hwId` usa o número do slot no lugar dele:

```json
[{"ts":1765300000,"tSTM0001":21.53,"tSTH0001":22.10,"uSTH0001":48.2}]
```

Responda `2xx` em menos de 4 s: só então o aparelho avança o cursor da telemetria. Outro status, ou uma resposta mais lenta, faz ele reenviar a partir do mesmo registro, então grave com uma chave que absorva a repetição (aparelho, `ts` e canal). O aparelho também tem os modos CSV e personalizado (`text/csv` ou o `Content-Type` configurado nele); quem espera JSON deve responder `415` aos outros, para a configuração errada aparecer em vez de sumir: o aparelho guarda os registros e os reenvia depois de corrigida.

---

## 6. Guia prático de operações do `SimutClient`

Obtenha o cliente para o aparelho desejado a partir do `SimutClientRegistry`:

```java
SimutClient client = registry.get("A1B2C3D4E5F60718");
```

### 6.1 Autenticação e troca de senha

Normalmente não é necessário chamar `login()` manualmente: qualquer método do `SimutClient` faz login sob demanda. Quando quiser validar credenciais no startup ou encerrar sessão explícita:

```java
// login() devolve false quando a conta ainda está com a senha temporária: o aparelho manda trocá-la primeiro.
if (!client.login()) {
    client.changeForcedPassword(novaSenhaForte);
}

// Com a troca pendente, as outras chamadas lançam SimutPasswordChangeRequiredException (HTTP 409):
try {
    client.listUsers();
} catch (SimutException.SimutPasswordChangeRequiredException ex) {
    client.changeForcedPassword(novaSenhaForte);
}

// Troca voluntária de senha de qualquer usuário:
client.changePassword("operador", senhaAtual, novaSenha);

// Encerramento explícito (o registry.close() já faz isso no shutdown do Tomcat):
client.logout();
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/arquitetura-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/arquitetura.svg">
  <img src="images/arquitetura.svg" alt="Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho." width="832">
</picture>

Onde o login acontece: entre o backend e o aparelho, pelo SDK, enquanto o front chama só a API do backend. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/login-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/login.svg">
  <img src="images/login.svg" alt="Sequência do login do SimutClient no aparelho SIMUT: GET /api/login_init devolve o nonce e o serial, POST /api/login envia o usuário, o SHA-256 da senha e o nonce, o aparelho responde com o cookie SIMUTSESS, as chamadas seguintes mandam Authorization: Bearer, e close() encerra a sessão com GET /logout." width="832">
</picture>

O que `login()` troca com o aparelho, o que acontece com a senha temporária e o que o `close()` manda ao sair. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/chamada-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/chamada.svg">
  <img src="images/chamada.svg" alt="Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException." width="832">
</picture>

O que acontece com a sessão em cada chamada: sem sessão, o login; com a sessão recusada, um novo login e um único reenvio; com a senha temporária, a `SimutPasswordChangeRequiredException`. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/equalizacao-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/equalizacao.svg">
  <img src="images/equalizacao.svg" alt="Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação." width="832">
</picture>

Onde o login entra na equalização: sem sessão, a releitura do aparelho começa pelo login do `SimutClient`, antes das cinco leituras de `fetchSnapshot()`. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

> **Sessão perdida antes da troca:** o aparelho responde `403 Forbidden` a `POST /api/force_chpass` tanto a um pedido sem sessão válida (15 minutos de ociosidade, ou outro login da mesma conta, que toma a sessão) quanto a uma conta sem troca pendente, e a resposta não diz qual. Por isso `changeForcedPassword`, quando já tinha uma sessão de antes, trata o `403` entrando de novo uma vez e reenviando a troca. Se o aparelho recusar de novo, a conta não tem troca pendente: a chamada lança `SimutApiException` com `getStatusCode() == 403`, depois de um login a mais. Se a sessão foi aberta pela própria chamada, ela está viva e o `403` só pode querer dizer que não há troca pendente: a exceção sai na hora, sem login extra. Conferido no código-fonte do firmware `v3.0.4-pro` (`WebManager_Auth.cpp`) e no simulador; este caminho ainda não rodou na placa.

### 6.2 Permissões, usuários e PIN do painel

#### Tabela de bits de permissão (`SimutPermissions`)

| Constante | Hex | Decimal | Descrição |
|---|---|---|---|
| `DASHBOARD` | `0x0001` | `1` | Leitura de dashboard/status |
| `HISTORY` | `0x0002` | `2` | Leitura de histórico |
| `LOGS` | `0x0004` | `4` | Leitura de logs de sistema |
| `SYS_CONFIG` | `0x0008` | `8` | Configuração de sistema |
| `NET_CONFIG` | `0x0010` | `16` | Configuração de rede/Wi-Fi/servidor |
| `FILE_READ` | `0x0020` | `32` | Leitura de arquivos |
| `FILE_UPLOAD` | `0x0040` | `64` | Envio de arquivos / OTA |
| `FILE_DELETE` | `0x0080` | `128` | Exclusão de arquivos |
| `USER_MGR` | `0x0100` | `256` | Gestão de usuários |
| `CALIB` | `0x0200` | `512` | Calibração e gravação de `/api/calib` |
| `ALARM_LIMITS` | `0x0400` | `1024` | Edição de limites de alarme |
| `ALARM_BLOCK` | `0x0800` | `2048` | Bloqueio/desbloqueio de alarme |
| `MAINT` | `0x1000` | `4096` | Modo manutenção |
| `DISPLAY_VIEW` | `0x2000` | `8192` | Capturas e espelhamento do display (v3.3.0-pro+) |
| `TERMINAL_VIEW` | `0x4000` | `16384` | Leitura e controle dos terminais ao vivo (v3.3.0-pro+) |

**Máscaras prontas e helpers:**
- `ALL_BITS` (`0x7FFF` / `32767`) a partir da v3.3.0-pro. Para as versões anteriores use `LEGACY_ALL_BITS` (`0x1FFF` / `8191`). As ações `add` e `perm` recusam valores acima do limite com `users.perms`, inclusive `FULL_ADMIN` (`0xFFFF` / `65535`).
- `RECOMMENDED_SERVICE_ACCOUNT` (`7433`) · `SERVICE_ACCOUNT_WITH_CALIB` (`7945`)
- `PANEL_OPERATOR` (`6144` = `ALARM_BLOCK | MAINT`) · `PANEL_OPERATOR_LIMITS` (`7168` = `ALARM_LIMITS | ALARM_BLOCK | MAINT`)
- `SimutPermissions.isSubset(requested, caller)` — valida antes de enviar se a conta de serviço tem todos os bits pedidos.
- `SimutPermissions.describe(mask)` — devolve `List<String>` legível para exibir no React.

#### Layout e terminais ao vivo (v3.3.0-pro+)

Com `DASHBOARD`, `client.getDashboardLayout()` lê o layout da conta atual. Para distribuir os painéis em duas colunas, use `client.setDashboardLayout("info,metr/sens;40,60")`. A string vazia restaura o padrão. Aguarde pelo menos 200 ms entre gravações do mesmo IP para evitar `429`. Excluir e recriar a conta remove a preferência. Para preservá-la ao ajustar permissões, use `setUserPermissions`.

Conceda `TERMINAL_VIEW` apenas a quem precisa de diagnósticos. A conta `server` de fábrica não tem esse acesso. Os terminais pertencem ao aparelho e são compartilhados entre as sessões. `START` apaga o histórico do canal e reinicia a sequência. Para consultar uma captura já ativa, use apenas `getTerminal`.

```java
// Importe io.github.angelointj.simut.model.TerminalSnapshot.
var canal = TerminalSnapshot.Channel.TEL;
var lote = client.getTerminal(canal, ultimoSeq);
for (var item : lote.items()) {
    if (item instanceof TerminalSnapshot.Telemetry tx) {
        registrarResultado(tx.status(), tx.latencyMs(), tx.truncated());
    }
    ultimoSeq = item.seq();
}
```

Comece com `ultimoSeq = 0L` e guarde o último item processado por canal. `next()` aponta para a próxima sequência que será atribuída. Usá-la como cursor pode pular uma transmissão. A prévia `payload()` pode estar incompleta. Evite registrar o conteúdo e os cabeçalhos. Para controlar uma captura, consulte o [exemplo Java](../java/README.md#layout-e-terminais-na-v330-pro).

#### Monitoramento de RAM e flash na v3.3.1-pro

O painel `mem` reúne os dois monitores no layout. Por exemplo, `client.setDashboardLayout("info,mem/sens;40,60")` coloca as informações do aparelho e os monitores na primeira coluna. Há até seis colunas. A API de diagnóstico usa canais separados, `MEM` e `FLASH`, ambos com `TERMINAL_VIEW`. Na v3.3.0-pro esses canais retornam HTTP `400`.

Consulte `getTerminal(canal, ultimoSeq)` para ler as amostras e o resumo. O aparelho mantém até 60 amostras por monitor, uma por segundo. O cursor filtra só as amostras. Enquanto a captura estiver ativa, `summary()` traz os totais desde o início ou a última limpeza, mesmo que `items()` esteja vazio. O resumo é nulo nas respostas de controle e quando o monitor está parado.

- `MemorySummary.maxFragmentationTenths()` mede décimos de ponto percentual. Divida por 10,0 para exibir a porcentagem.
- `FlashSummary.sectorErases()` mapeia somente os setores com apagamentos. Os tempos de interrupções desabilitadas estão em microssegundos.
- Em `Telemetry`, `trace()` pode ser nulo. Quando presente, traz o contexto e os tempos de DNS, TCP, TLS e HTTP em milissegundos. Os contextos `-207`, `-208` e `-209` indicam, respectivamente, falha de DNS, tempo esgotado na conexão TCP e conexão recusada.

#### Operações de usuários e PIN

```java
// 1. Consultar política ativa de PIN antes de validar no formulário do React
PinPolicy policy = client.getPinPolicy();
String pinNormalizado = policy.normalizePin(" 1234ab ");
if (!policy.isValidPin(pinNormalizado)) {
    throw new IllegalArgumentException("PIN fora da política do aparelho");
}

// 2. Criar usuário com ou sem PIN do painel
CreatedUser created = client.createUser(
    "maria",
    SimutPermissions.PANEL_OPERATOR_LIMITS,
    pinNormalizado // ou null / "" para criar sem PIN
);
// ATENÇÃO: temporaryPassword() é retornada UMA ÚNICA VEZ pelo aparelho!
String senhaUnica = created.temporaryPassword();
if (created.pinRejected()) {
    // O usuário FOI criado, porém SEM PIN no painel (ex.: PIN duplicado ou fora da política).
    // Exiba um aviso explícito no React para o administrador definir o PIN depois.
}

// 3. Listar usuários
List<SimutUser> users = client.listUsers();

// 4. Definir ou remover PIN de um usuário existente
// O 1º PIN cadastrado para o admin pode provocar reboot do aparelho;
// setUserPin(userId, pin) aguarda o reboot automaticamente se ocorrer.
client.setUserPin(2, "9012");
client.setUserPin(2, "9012", true); // equivalente explícito com waitForReboot = true
client.clearUserPin(2);

// 5. Resetar senha (também devolve senha temporária de entrega única)
CommitResult.IssuedCredential cred = client.resetUserPassword(2);
String novaSenhaTemp = cred.password();

// 6. Mudar só as permissões (firmware v3.1.0-pro em diante): a senha, a troca pendente e o PIN ficam.
//    Uma recusa vira SimutRejectedException; na v3.0.4-pro a recusa é users.type.
client.setUserPermissions(2, SimutPermissions.PANEL_OPERATOR);

// 7. Atualizar nome, permissões ou PIN recriando a conta (o único jeito na v3.0.4-pro; a conta
//    recebe NOVA senha temporária). O SDK valida antes com _dry=1: se o firmware rejeitar (ex.:
//    users.perms fora da máscara da conta de serviço), lança SimutRejectedException SEM apagar o usuário original.
CreatedUser updated = client.updateUserPermissions(2, "maria", SimutPermissions.PANEL_OPERATOR, null);

// 8. Remover usuário
client.deleteUser(2);
```

**Quem muda as permissões de quem** (`setUserPermissions`, v3.1.0-pro), como o aparelho decide; ele recusa a conta com `users.id` e os bits com `users.perms`:

| Quem pede | Pode mudar | Pode gravar |
|---|---|---|
| Um administrador (o `id` 0, ou uma conta com `FULL_ADMIN`) | Qualquer conta, menos o `id` 0 e a própria | Qualquer bit que a versão aceite, pondo e tirando |
| A conta `server` | Qualquer conta, menos a própria e as de administrador | Tira qualquer bit; só acrescenta bits que tem |
| Outra conta com `USER_MGR` | Só contas com todos os bits dentro dos dela; nunca o administrador, a `server` nem a própria | Tira qualquer bit; só acrescenta bits que tem |

**A conta `server` na v3.1.0-pro:** `deleteUser` e `setUserPin` sobre ela recebem `users.id` de qualquer conta; `resetUserPassword`, de quem não é administrador nem ela mesma; `createUser("server", ...)`, em qualquer caixa, recebe `users.name`; e `updateUserPermissions` sobre ela para no ensaio `_dry=1` com `users.id`, sem tocar na conta.

**Nomes de conta** (`createUser` e `updateUserPermissions`): o SDK aplica as regras do firmware (`isValidName(nome, 15)`: 1 a 15 bytes UTF-8 depois do *trim* por `isspace`, sem caracteres de controle, sem `"` nem `\`, sem surrogate solto) e recusa também `]` e `}` com `IllegalArgumentException`, antes de qualquer requisição. Motivo: o leitor de `users.actions` do firmware (`v3.0.4-pro`) encerra o array no primeiro `]` e cada ação na primeira `}`, mesmo dentro de uma string. Em `updateUserPermissions` (um `del` seguido de um `add`), um `]` no nome faria o `add` sumir sem aparecer em `rejected`: a conta seria apagada e não recriada, e nem o ensaio `_dry=1` perceberia, porque usa o mesmo leitor.

### 6.3 Sensores, varredura e renomeação

```java
// Leituras em tempo real e metadados de saúde
DeviceStatus status = client.getStatus();

// Lista combinada de configuração (GET /api/sensors) + limites/manutenção (GET /api/alarms)
List<SimutSensor> sensors = client.listSensors();

// Varredura de barramento (OneWire / I2C) para descobrir novos sensores ligados.
// O firmware entrega o resultado uma vez só: varreduras do mesmo cliente são feitas uma de cada vez.
// O prazo começa na chamada e conta também a espera pela varredura de outra thread do mesmo cliente:
// quem ainda espera no fim dele sai com SimutException sem iniciar a sua, e uma interrupção encerra
// a espera com SimutException, mantendo o sinal de interrupção da thread.
List<ScanFoundSensor> encontrados = client.scanSensors(Duration.ofSeconds(15));
```

> **Prazo da varredura:** `scanSensors` exige prazo positivo (`null` vale 15 s). Zero ou negativo lança `IllegalArgumentException` antes de qualquer pedido, porque `POST /api/action?op=sensor_scan` já inicia a varredura na placa e uma chamada sem tempo para ler o resultado a deixaria varrendo sem ninguém para lê-lo. Depois de iniciar a varredura, o SDK consulta o resultado ao menos uma vez antes de olhar o prazo: com um prazo mínimo, uma varredura que já terminou é devolvida, e uma que ainda corre dá `SimutException` de tempo esgotado.

#### Regra crítica de renomeação (validada em hardware real Pico 2 W `3.0.4-pro`)

O `SimutClient` oferece dois métodos de renomeação, com comportamentos distintos no firmware:

| Método | Endpoint usado | Reboot? | Persiste em DS18B20 pareado? | Persiste em DHT22/BME280/BMP280? | Requisitos |
|---|---|---|---|---|---|
| **`renameSensorsLive(...)`** *(recomendado)* | `POST /api/calib` | **Não** (ao vivo) | **Sim** (grava no `/calib.csv` preservando a curva de calibração) | **Sim** | Bit `CALIB` (`7945`), relógio válido no aparelho e intervalo mínimo de 5 s |
| `renameSensors(..., waitForReboot)` | `POST /api/commit_all` (`slots`) | **Sim** | **Não** até a `v3.1.1-pro` (no boot, o DS18B20 pareado recarrega `friendlyName` do `/calib.csv`); **Sim** a partir da `v3.2.4-pro` (ainda com reinício) | **Sim** | Bit `SYS_CONFIG` |

> **Por que isso importa:** durante a verificação em hardware real (Pico 2 W com firmware `3.0.4-pro`), renomear um DS18B20 pareado apenas via `commit_all` (`slots`) mostrou o nome alterado antes do boot, mas no boot seguinte o firmware (`AppManager_Sensors.cpp`) recarregou o nome antigo do `/calib.csv`. A partir da `v3.2.4-pro`, `commit_all` (`slots`) também atualiza `/calib.csv`, mas ainda reinicia o aparelho. Por isso, **use sempre `renameSensorsLive` como padrão** quando a conta tiver `CALIB` (`7945`):

```java
// Renomeia os slots 0 e 1 ao vivo, sem reiniciar o aparelho e persistindo em /calib.csv
client.renameSensorsLive(Map.of(
    0, "Freezer Vacinas",
    1, "Geladeira Copa"
));

// Alternativa com reboot (apenas para sensores sem ROM pareada ou sem CALIB):
CommitResult res = client.renameSensors(Map.of(2, "Sala Servidores"), true);
```

> **Slot sem sensor ativo:** o firmware pula, sem avisar, o slot que não tem sensor ativo (`WebManager_Calib.cpp`, `v3.0.4-pro`): `renameSensorsLive` recebe `200` e nada é renomeado. O SDK não pergunta antes (seria um pedido a mais ao aparelho): confira com `listSensors()` (`SimutSensor.active()`) quais slots têm sensor ativo. O simulador se comporta igual, e um teste de integração fixa isso.

> **Nunca altere `hwId`:** o SDK preserva automaticamente o `hwId` de cada slot. Use `hwId` como chave imutável das séries temporais no PostgreSQL; `name` é apenas o rótulo amigável exibido na tela e no React.

### 6.4 Limites de alarme e manutenção ao vivo (sem reboot)

Edições em `alarms.sensors[]` são aplicadas **imediatamente sem reiniciar** o SIMUT:

```java
// Atualiza limites de temperatura do slot 0 e ativa o alarme
AlarmLimitsUpdate update = AlarmLimitsUpdate.forSlot(0)
    .temp(-22.0, -15.0)
    .active(true)
    .build();
client.updateAlarms(List.of(update));

// Exemplo com dois canais no mesmo slot (ex.: DHT22/BME280 com temperatura e umidade)
AlarmLimitsUpdate dht = AlarmLimitsUpdate.forSlot(1)
    .temp(ChannelLimit.of(18.0, 25.0))
    .hum(ChannelLimit.of(30.0, 65.0))
    .build();
client.updateAlarms(List.of(dht));

// Ativar modo manutenção no slot 0 por 30 minutos (1800 s). Máximo: SimutClient.MAINT_MAX_SEC = 2.592.000 s (30 dias).
// Fora de 0..MAINT_MAX_SEC o SDK lança IllegalArgumentException antes de enviar: acima do teto o firmware
// cortaria a janela em 30 dias, APLICARIA e ainda listaria "maint" em rejected.
client.setMaintenance(0, 1800);

// Encerrar manutenção imediatamente:
client.setMaintenance(0, 0);

// Bloquear/desbloquear alarme de um slot:
client.setAlarmEnabled(0, false);
```

> **Slot sem sensor ativo:** a seção `alarms` do `commit_all` só atua num slot cujo sensor está ativo (`WebManager_Commit.cpp`, `v3.0.4-pro`). Em `updateAlarms`, `setMaintenance` e `setAlarmEnabled`, um slot de `0` a `15` sem sensor ativo recebe `200`, sem nada aplicado e sem nada em `rejected`: a chamada parece ter dado certo e não fez nada. O SDK não confere isso por conta própria (seria um pedido a mais ao aparelho): confira com `listSensors()` (`SimutSensor.active()`). Um slot fora de `0..15` o SDK recusa antes de enviar.

> **Manter um lado do limite:** `temp`, `hum`, `press` e `lux` do `AlarmLimitsUpdate.Builder` aceitam um `ChannelLimit`, e um lado `null` sai como `null`: o firmware mantém aquele limite (`new ChannelLimit(null, 300.0)` mantém o mínimo e muda o máximo; `jsonLimitPair`, `WebJsonSlice.h`, `v3.0.4-pro`).

> **Limites calculados:** o firmware lê cada limite pelo texto do número (`parseFloatStrict`): sinal opcional, dígitos e no máximo um ponto, até 15 dígitos, sem expoente; fora disso responde `400 Alarm limit is not a number`. O SDK envia como está todo limite que já cabe nesse formato e reescreve os outros: `0.1 + 0.2` (`0.30000000000000004`) sai `0.3`, `0.0005` (`5.0E-4`) sai `0.0005`, sempre como o menor decimal do float que o aparelho guarda. Abaixo de `1e-6`, o que não cabe sai arredondado a 14 casas; quando nem o float cabe em 15 dígitos (a partir de `1.0000001e15`, pois `1e15` ainda sai em 15 dígitos como `999999990000000`), o SDK lança `IllegalArgumentException` antes de enviar. O aparelho guarda cada limite como `float` (cerca de 7 algarismos significativos) e o devolve com duas casas em `GET /api/sensors`, de onde `listSensors()` lê os limites, e com uma em `GET /api/alarms`. Conferido na Pico W em 2026-12-09 ([detalhes](VERIFICATION.md#medições-na-bancada-física-2026-12-09-pico-w-limites-de-alarme)).

> **`rejected` não significa "nada mudou":** o firmware aplica e grava todo item aceito do lote, mesmo listando outros em `rejected` (HTTP `200`, `status` `"ok"`). Quando `updateAlarms` lança `SimutRejectedException`, consulte `getCommitResult()` (`applied`, `rejected`) antes de dizer ao operador que a alteração falhou.

#### Faixas aceitas pelo firmware

Fora delas o aparelho responde `400 Alarm limit outside channel range` e não aplica nada do pedido (`limOk` em `WebManager_Commit.cpp`, valores de `SensorChannelTable.h`, firmware `v3.0.4-pro`). Medidas na Pico W em 2026-12-09, com a borda de cada lado ([detalhes](VERIFICATION.md#medições-na-bancada-física-2026-12-09-pico-w-limites-de-alarme)):

| Canal | Campo | Mínimo | Máximo | Unidade |
|---|---|---|---|---|
| Temperatura | `temp` | `-327.68` | `327.66` | °C |
| Umidade | `hum` | `0.0` | `102.3` | % UR |
| Pressão | `press` | `0.0` | `1638.3` | hPa |
| Luminosidade | `lux` | `0.0` | `167772.15` | lx |

Cada limite volta como o `float` que o aparelho guarda: o teto da luminosidade, `167772.15`, volta `167772.16` em `listSensors()`.

O firmware não recusa mínimo maior ou igual ao máximo: ele aceita com `200` e reescreve o máximo como mínimo + `0.1` (limitado ao teto do canal), sem avisar. Envie sempre `min < max`, comparando como `float`: `5.0` e `5.0000001` são o mesmo `float`.

### 6.5 Escape hatch avançado (`commitAll` e `waitForOnline`)

Para payloads customizados de `commit_all` (como validação `dry` sem gravar na flash ou ajustes de `sys`), utilize:

```java
// alarms.sensors[] identifica o slot pelo campo "idx" (um item sem "idx" é ignorado pelo firmware, sem rejected)
CommitResult dryRun = client.commitAll("{\"alarms\":{\"sensors\":[{\"idx\":0,\"active\":true}]}}", true, false, false);
// Num ensaio, reboot() == true quer dizer "um commit real reiniciaria": o aparelho não reinicia e a sessão continua válida.
// Se precisar aguardar o aparelho voltar após um reboot manual (sempre sonda ao menos uma vez:
// com Duration.ZERO, volta se o aparelho está no ar e lança SimutException se não está):
client.waitForOnline(Duration.ofSeconds(45));
```

---

## 7. Tratamento de erros e mapeamento para a API do React

Todas as falhas do SDK herdam de `SimutException` (`RuntimeException`). No backend Tomcat, traduza cada subclasse para um status HTTP previsível para o React. Uma regra guia a tabela: a sessão com o aparelho é da conta de serviço do servidor, não do usuário do React. Nunca devolva `401` ou `403` por uma falha dela: o front costuma tratar `401` como "sua sessão expirou" e mandaria o usuário ao login por um problema que só o administrador do servidor resolve.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/arquitetura-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/arquitetura.svg">
  <img src="images/arquitetura.svg" alt="Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho." width="832">
</picture>

Onde as exceções do SDK nascem e onde a API do front as recebe: o backend chama o aparelho pelo SDK e responde ao front em `/simut/api/*`. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/login-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/login.svg">
  <img src="images/login.svg" alt="Sequência do login do SimutClient no aparelho SIMUT: GET /api/login_init devolve o nonce e o serial, POST /api/login envia o usuário, o SHA-256 da senha e o nonce, o aparelho responde com o cookie SIMUTSESS, as chamadas seguintes mandam Authorization: Bearer, e close() encerra a sessão com GET /logout." width="832">
</picture>

De onde saem as exceções do login: `SimutException` quando o serial não é o do uid registrado, `SimutAuthException` no bloqueio e na recusa, e `SimutPasswordChangeRequiredException` no `409` da chamada seguinte, quando a senha é temporária (o próprio `login()` devolve `false`). A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/chamada-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/chamada.svg">
  <img src="images/chamada.svg" alt="Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException." width="832">
</picture>

De onde saem as outras exceções: `SimutException` no prazo, no teto de tamanho e na rede, `SimutBusyException` quando as esperas do `Retry-After` se esgotam e `SimutApiException` nos demais status. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/equalizacao-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/equalizacao.svg">
  <img src="images/equalizacao.svg" alt="Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação." width="832">
</picture>

Onde o webhook devolve erro e onde não: as recusas com o status e o código, o `503` com `Retry-After` quando o banco falha, e a falha da releitura, que só vai para o log. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

| Exceção Java | Quando ocorre | Dados úteis na exceção | HTTP recomendado para o React |
|---|---|---|---|
| `SimutAuthException` | O aparelho recusou a conta de serviço: senha errada, sessão recusada ou IP bloqueado por tentativas | `getStatusCode()`, `getErrCode()`, `getLockSec()` | `502 Bad Gateway`, com um código como `device_auth_failed` (e, se `getLockSec() > 0`, quando tentar de novo) |
| `SimutPasswordChangeRequiredException` | HTTP `409`: a senha temporária da conta de serviço precisa ser trocada antes de qualquer outra ação | `getStatusCode()` (`409`) | `502 Bad Gateway`, com um código como `device_password_change_required`: quem resolve é o administrador do servidor (`changeForcedPassword`) |
| `SimutRejectedException` | `POST /api/commit_all` devolveu HTTP `200`, mas com campos no array `rejected` | `getRejectedFields()`, `getCommitResult()` | `422 Unprocessable Entity` com lista de campos rejeitados |
| `SimutBusyException` | HTTP `503` com `Retry-After` (display em uso) depois de esgotar `maxBusyRetries` | `getRetryAfterSec()` | `503 Service Unavailable` + header `Retry-After` |
| `SimutApiException` | Outros erros HTTP (`400`, `403`, `404`, `422`, `429`, `500`) e `503` **sem** `Retry-After`, que é condição duradoura e não é repetido (ex.: `NTP not synced` em `/api/calib`) | `getStatusCode()`, `getResponseBody()` | `400`, `404`, `422` e `429`, que dependem do pedido: repasse o status com a mensagem. `403` (falta uma permissão à conta de serviço) e `5xx`: `502` |
| `SimutException` | Falha de rede, resposta que não terminou dentro do `requestTimeout` (cabeçalhos e corpo; a causa é uma `HttpTimeoutException`), resposta acima de 256 KiB, aparelho reiniciando (fora do ar) ou que não voltou no `waitForOnline`; cliente já fechado (`close()`), inclusive a chamada que dormia numa retentativa quando ele foi fechado; resposta malformada (campo obrigatório ausente, número com fração ou fora da faixa, caractere de controle cru em texto) | `getMessage()`, `getCause()` | `504 Gateway Timeout` / `502 Bad Gateway` |

---

## 8. Desenvolvimento e testes sem placa física (Simulador + OpenAPI)

### Subindo o simulador local

**Com Python 3 diretamente (porta `18081`):**

```bash
python3 simulator/simut_sim.py --port 18081                        # firmware v3.4.1-pro
python3 simulator/simut_sim.py --port 18082 --firmware 3.0.4-pro   # a primeira versão suportada
```

O simulador usa a v3.4.1-pro por padrão. Para testar a versão anterior, acrescente `--firmware 3.4.0-pro`. O [README do simulador](../simulator/README.md#calibração-na-v340-pro-e-na-v341-pro) explica como simular um sensor sem calibração e lista as versões disponíveis.

**Ou com Docker Compose (dois aparelhos simultâneos, `:18081` na v3.4.1-pro e `:18082` na v3.0.4-pro):**

```bash
docker compose -f simulator/docker-compose.yml up -d
```

### Contas padrão do simulador

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/login-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/login.svg">
  <img src="images/login.svg" alt="Sequência do login do SimutClient no aparelho SIMUT: GET /api/login_init devolve o nonce e o serial, POST /api/login envia o usuário, o SHA-256 da senha e o nonce, o aparelho responde com o cookie SIMUTSESS, as chamadas seguintes mandam Authorization: Bearer, e close() encerra a sessão com GET /logout." width="832">
</picture>

O login do `SimutClient` no aparelho: o `nonce` e o serial, o SHA-256 da senha, a sessão `SIMUTSESS` e o logout. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

| Usuário | Senha inicial | Permissões | Observação |
|---|---|---|---|
| `admin` | `admin1234` | `65535` (`FULL_ADMIN`) | Administrador completo; o PIN do painel, `1234`, pede troca |
| `servidor` | `servidor1234` | `7945` (`SERVICE_ACCOUNT_WITH_CALIB`) | Conta de serviço pronta para o backend |
| `server` | Desconhecida | `7433` (`RECOMMENDED_SERVICE_ACCOUNT`) | Da v3.1.0-pro em diante: a conta fixa do aparelho, como num aparelho real. Para usá-la, siga o [§2](#a-conta-de-serviço-no-simut): o `admin` faz o reset, e a `server` troca a senha de uso único |

Nem `admin` nem `servidor` pedem troca de senha. Para outras senhas, use `--admin-pass` e `--service-pass` (ou `SIMUT_ADMIN_PASS` e `SIMUT_SERVICE_PASS`, como no `docker-compose.yml`).

### Rotas de simulação e injeção de falhas (`/_sim/*`)

Use `curl` para simular eventos do hardware real durante o desenvolvimento do backend e do React:

```bash
# Ver o estado do aparelho virtual: uid, CRC da configuração (cfg), sessões abertas, logins feitos, reboot e toque em andamento
curl -s http://localhost:18081/_sim/state | python3 -m json.tool

# Simular toque humano no display TFT por 5 segundos (provoca 503 Display in use)
curl -X POST 'http://localhost:18081/_sim/touch?sec=5'

# Simular um operador mudando, no display, os limites de temperatura do slot 0: muda o CRC (X-SIMUT-Cfg) e posta
# o evento alarm_lim no --webhook-url. Também aceita hum e press ([min, max]), active (alarme ligado) e maint (segundos);
# não renomeia sensores.
curl -X POST http://localhost:18081/_sim/panel_edit \
  -H 'Content-Type: application/json' \
  -d '{"slot": 0, "temp": [3.0, 7.0], "user": "operador"}'

# Restaurar estado inicial limpo do simulador
curl -X POST http://localhost:18081/_sim/reset
```

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/chamada-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/chamada.svg">
  <img src="images/chamada.svg" alt="Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException." width="832">
</picture>

O que o `SimutClient` faz quando o simulador responde `503` com `Retry-After`, como no toque no display: espera, reenvia e, se as esperas acabam, lança a `SimutBusyException`. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/equalizacao-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/equalizacao.svg">
  <img src="images/equalizacao.svg" alt="Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação." width="832">
</picture>

O que o `POST /_sim/panel_edit` põe em movimento: o CRC (`X-SIMUT-Cfg`) muda, o simulador posta ao webhook e o backend relê o aparelho pelo SDK. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

### Usando o contrato OpenAPI no frontend React

O arquivo [`../openapi/simut-api.yaml`](../openapi/simut-api.yaml) (OpenAPI `3.1.0`) serve como referência oficial dos payloads, enums e limites. Para validar alterações no contrato:

```bash
python3 openapi/validate_openapi.py
```

---

## 9. Validação local de qualidade e checklist de produção

Antes de abrir PR ou gerar artefato para o Tomcat, rode todos os 11 portões locais de qualidade (o mesmo `ci_local.py` roda no GitHub Actions a cada push):

```bash
python3 tools/ci_local.py
```

Os portões rodam com um JDK 21, o Java do ambiente suportado: o `ci_local.py` procura um em `SIMUT_JDK21_HOME`, `JAVA_HOME`, no `javac` do `PATH`, em `/usr/lib/jvm`, no SDKMAN e em `~/.local/opt`. Sem um JDK 21, um portão a mais, `J`, reprova a rodada, e os outros onze rodam assim mesmo. O portão 0 precisa de `uv` (`uvx`) para rodar `ruff` e `mypy` em versão fixa (ou os binários exatos no `PATH`), o portão 9 precisa de Node.js 20+ para validar o JavaScript do laboratório, o portão 10 precisa do Maven (procurado em `MAVEN_CMD`, no `PATH` e em `~/.local/opt/apache-maven-*`), e os portões que leem YAML/JSON Schema precisam do PyYAML e do jsonschema: `python3 -m pip install -r tools/requirements-ci.txt` (no Ubuntu, `sudo apt install maven python3-yaml python3-jsonschema`).

Os portões executam, um por linha no resumo e todos mesmo que um falhe: (0) lint e tipagem Python com `ruff` e `mypy` em versão fixa (`check_python_quality.py --selftest`); (1) varredura de segredos em arquivos rastreados e não rastreados (`scan_secrets.py --selftest`); (2) validação do contrato OpenAPI 3.1 (`validate_openapi.py`); (3) mutantes do contrato (`check_openapi_mutants.py`); (4) suíte do simulador sem nenhum warning (`run_strict_unittest.py simulator`); (5) build Java com `-Xlint:all -Werror` e as suítes unitária, de comportamento contra aparelho falso e de integração contra o simulador (`java/build_and_test.sh`); (6) paridade SHA-256 Latin-1 Python ↔ Java (`check_sha256_parity.py`); (7) índice, links e âncoras da documentação (`check_docs_index.py --selftest`); (8) autotestes de `tools/`; (9) backend, scripts, JS e CSP do laboratório (`lab/test_lab.py`); (10) build Maven de release reproduzível (dois builds, os três JARs idênticos byte a byte) e o exemplo Tomcat compilado contra ele (`check_maven_build.py`). Os resultados datados e o registro da validação em hardware físico (Pico 2 W em 2026-12-08 e Pico W em 2026-12-09, firmware `3.0.4-pro`) estão em [`VERIFICATION.md`](VERIFICATION.md). A bancada em placa (os testes `SimutBench*` e `tools/bench_openapi_parity.py`) não roda no CI, porque precisa de uma placa; os passos para repeti-la estão no mesmo arquivo.

### Checklist antes de ir para produção

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/arquitetura-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/arquitetura.svg">
  <img src="images/arquitetura.svg" alt="Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho." width="832">
</picture>

O ambiente que o checklist confere, de ponta a ponta: o front, o backend no Tomcat, os aparelhos e o PostgreSQL. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

- [ ] Conta de serviço própria do servidor: a `server` do aparelho (v3.1.0-pro) ou uma conta criada à mão com esse nome (v3.0.4-pro), com a máscara `7945` (`SERVICE_ACCOUNT_WITH_CALIB`), ou `7433` sem renomeação ao vivo ([§2](#a-conta-de-serviço-no-simut)).
- [ ] Senha de uso único (reset) ou temporária da conta de serviço já trocada (`changeForcedPassword` concluído) e guardada só no servidor.
- [ ] Credenciais injetadas via variáveis de ambiente ou cofre do Tomcat (nunca hardcoded no código ou no React).
- [ ] `SimutClientRegistry` instanciado como singleton no `ServletContextListener` com `Executors.newVirtualThreadPerTaskExecutor()` e encerrado com `registry.close()`.
- [ ] Endpoint receptor de telemetria/alarme lendo `X-SIMUT-Cfg` e chamando `syncIfConfigChangedAsync(...)` para equalizar o PostgreSQL.
- [ ] Relógio NTP habilitado nos aparelhos para garantir funcionamento de `renameSensorsLive(...)`.
- [ ] Comunicação em HTTPS (`SimutConfig.https(...)`) ou em VLAN/rede isolada dedicada à instrumentação.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/login-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/login.svg">
  <img src="images/login.svg" alt="Sequência do login do SimutClient no aparelho SIMUT: GET /api/login_init devolve o nonce e o serial, POST /api/login envia o usuário, o SHA-256 da senha e o nonce, o aparelho responde com o cookie SIMUTSESS, as chamadas seguintes mandam Authorization: Bearer, e close() encerra a sessão com GET /logout." width="832">
</picture>

O login do `SimutClient` no aparelho: o `nonce` e o serial, o SHA-256 da senha, a sessão `SIMUTSESS` e o logout. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/chamada-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/chamada.svg">
  <img src="images/chamada.svg" alt="Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException." width="832">
</picture>

O caminho de cada chamada em produção: a sessão, o prazo, as esperas e as exceções que o backend precisa tratar. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/equalizacao-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="images/equalizacao.svg">
  <img src="images/equalizacao.svg" alt="Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação." width="832">
</picture>

A equalização que roda em produção: o `POST` do aparelho, a gravação, a resposta, a releitura pelo SDK quando o `X-SIMUT-Cfg` muda e o estado gravado no PostgreSQL. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.
