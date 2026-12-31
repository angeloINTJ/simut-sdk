# simut-sdk

Kit open-source de integração para servidores que se comunicam com aparelhos **SIMUT** ([`angeloINTJ/simut`](https://github.com/angeloINTJ/simut)).

> **Novo por aqui?** Leia o **[Manual de Uso e Integração (`docs/MANUAL.md`)](docs/MANUAL.md)** para o guia passo a passo com Tomcat 11, Java 21, PostgreSQL, React, Simulador e OpenAPI, e copie o **[backend de exemplo (`examples/tomcat11-postgresql/`)](examples/tomcat11-postgresql/README.md)**, que roda nesse ambiente.

O projeto reúne contrato de API, simulador local e biblioteca cliente para reduzir a curva de aprendizado e encapsular as particularidades da API REST de microcontrolador do SIMUT (autenticação em dois passos com SHA-256 em Latin-1, limite de 3 sessões, serialização de requisições por aparelho, `rejected` dentro de HTTP `200`, `503 Display in use` e reinícios ao provisionar/renomear sensores).

## Escopo de suporte

O `simut-sdk` é uma cortesia gratuita, sob a licença MIT, para quem integra servidores aos aparelhos SIMUT que rodam o **simut-pro**, firmware de código fechado. Este repositório não traz nem cita o código do firmware: descreve o comportamento dele.

- **Firmware:** simut-pro **v3.0.4-pro ou mais novo**, na Pico W e na Pico 2 W (variantes com painel `release` / `releasetwo`). Firmware anterior não é suportado. Para ver a versão de um aparelho, use `client.getStatus().version()` (o campo `sys.ver` de `/api/status`), que devolve, por exemplo, `3.1.0-pro`. Em variantes sem painel (`alpha` e `air`), `GET /api/config` omite `pin_*` (`getPinPolicy()` devolve os valores padrão), `sys.pin_*` é ignorado no `commit_all`, e na variante `air` `_dry=1` e `_nosave=1` respondem `400` (portanto `updateUserPermissions()` não tem o fallback via `_dry=1` na `v3.0.4-pro`).
- **Ambiente:** um só, por enquanto: servidor **Ubuntu Server** com **Tomcat 11**, **Java 21** e **PostgreSQL**, e front **React / TypeScript** (Node.js 20+) que fala só com o backend. Outros ambientes podem vir depois, cada um provado como este.
- **Evolução:** o SDK acompanha o simut-pro. Cada versão nova do firmware é conferida contra o contrato, o simulador e o SDK antes de entrar na tabela abaixo, e o que ela mudar sai numa versão nova do SDK, registrada no [`CHANGELOG.md`](CHANGELOG.md). Enquanto a versão do SDK for 0.x, uma versão menor pode mudar a API: fixe a versão exata no `pom.xml`.

| `simut-sdk` | Firmware testado | Ambiente testado |
|---|---|---|
| Em desenvolvimento | [`3.4.0-pro` e `3.4.1-pro`](docs/VERIFICATION.md#calibração-nas-versões-340-pro-e-341-pro) no simulador. Bancada física com `3.4.1-pro` no Pico W e no Pico 2 W via Wi-Fi, incluindo recuperação sem NTP por HTTPS. | E2E local com Tomcat 11, Java 21 e PostgreSQL 16 e 18 |
| 0.4.0 | Simulador e Pico W Wi-Fi com [`3.3.1-pro` em 2026-12-29](docs/VERIFICATION.md#compatibilidade-com-a-v331-pro-2026-12-29) e [`3.3.0-pro` em 2026-12-28](docs/VERIFICATION.md#compatibilidade-com-a-v330-pro-2026-12-28). Bancada física parcial nas duas versões. | E2E local com Tomcat 11, Java 21 e PostgreSQL 16 e 18 |
| 0.3.0 | simut-pro `3.2.6-pro` (incluindo mudanças da `3.2.5-pro`): Pico W (Wi-Fi e Ethernet ENC28J60) e Pico 2 W em 2026-12-26, com a bancada completa e o exemplo, e simulador nas cinco versões em 2026-12-26 | Ubuntu 26.04 LTS, Tomcat 11.0.30 (tarball da Apache), JDK 21.0.13.1, PostgreSQL 16.16 e 18.7 |
| 0.2.3 | simut-pro `3.2.4-pro`: Pico W e Pico 2 W em 2026-12-20, com a bancada completa e o exemplo, e simulador nas quatro versões em 2026-12-20 | Ubuntu 26.04 LTS, Tomcat 11.0.30 (tarball da Apache), JDK 21.0.13.1, PostgreSQL 16.16 e 18.7 |
| 0.2.2 | simut-pro `3.1.1-pro`, `3.1.0-pro` e `3.0.4-pro`: simulador e E2E local em 2026-12-17; bancada física pendente | Ubuntu 26.04 LTS, Tomcat 11.0.30 (tarball da Apache), JDK 21.0.13.1, PostgreSQL 16.16 e 18.7 |
| 0.2.1 | simut-pro `3.1.1-pro`: Pico 2 W em 2026-12-13, com a bancada completa e o exemplo, e simulador em 2026-12-13. `3.1.0-pro`: simulador em 2026-12-13 e Pico W em 2026-12-12, com o código da 0.2.0. `3.0.4-pro`: simulador em 2026-12-13 | Ubuntu 26.04 LTS, Tomcat 11.0.30 (tarball da Apache), JDK 21.0.13.1, PostgreSQL 16.16 e 18.7 |
| 0.2.0 | simut-pro `3.1.0-pro`: Pico W em 2026-12-12; na Pico 2 W, só a suíte de verificação, porque o watchdog do firmware reiniciou a placa durante as outras. `3.0.4-pro`: simulador em 2026-12-12 e Pico W em 2026-12-10, com o código da 0.1.0 | Ubuntu 26.04 LTS, Tomcat 11.0.30 (tarball da Apache), JDK 21.0.13.1, PostgreSQL 16.16 e 18.7 |
| 0.1.0 | simut-pro `3.0.4-pro`: Pico W em 2026-12-10; Pico 2 W em 2026-12-08, com o código de antes das revisões | Ubuntu 26.04 LTS, Tomcat 11.0.30 (tarball da Apache), JDK 21.0.13.1, PostgreSQL 16.16 e 18.7 |

Os detalhes de cada teste estão em [`docs/VERIFICATION.md`](docs/VERIFICATION.md).

## Arquitetura

O front fala só com o backend. O backend fala com cada aparelho pelo SDK, uma chamada por vez, e guarda no PostgreSQL o que os aparelhos mandam pelo webhook. A figura mostra o exemplo de [`examples/tomcat11-postgresql/`](examples/tomcat11-postgresql/README.md), que roda no ambiente suportado.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/arquitetura-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/arquitetura.svg">
  <img src="docs/images/arquitetura.svg" alt="Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho." width="832">
</picture>

O ambiente suportado de ponta a ponta: o front chama o backend no Tomcat, o backend chama cada aparelho pelo SDK e recebe o webhook deles, e o PostgreSQL guarda o que chega. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/equalizacao-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/equalizacao.svg">
  <img src="docs/images/equalizacao.svg" alt="Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação." width="832">
</picture>

O caminho de cada `POST` do aparelho ao webhook: o backend confere o pedido, grava no PostgreSQL, responde e, se o `X-SIMUT-Cfg` mudou, relê o aparelho pelo SDK e grava o estado. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

## Instalação

Para usar o **simut-sdk 0.4.0** com o simut-pro **3.3.1-pro**, inclua esta dependência no `pom.xml` do backend. O Maven busca o SDK no Maven Central.

```xml
<dependency>
    <groupId>io.github.angelointj</groupId>
    <artifactId>simut-sdk</artifactId>
    <version>0.4.0</version>
</dependency>
```

Cada [release no GitHub](https://github.com/angeloINTJ/simut-sdk/releases) traz o mesmo JAR, as fontes, o Javadoc, a assinatura de cada um e o `SHA256SUMS`; o [`SECURITY.md`](SECURITY.md#conferir-o-que-você-baixou) mostra como conferi-los. Para compilar a partir do código, veja o [MANUAL §3](docs/MANUAL.md#3-instalação-e-compilação-do-sdk-java).

## Foco da integração

- **Calibração na v3.4.0-pro e na v3.4.1-pro (em desenvolvimento).** [Identificação de sensores bloqueados, consulta de curvas e cadastro padrão sem NTP](java/README.md#calibração-na-v340-pro-e-na-v341-pro).
- **Diagnósticos na v3.3.1-pro.** [Monitores de RAM e flash](java/README.md#diagnósticos-na-v331-pro), tempos de conexão HTTP por etapa e painel `mem`.
- **Painel e terminais na v3.3.0-pro.** O SDK lê e salva o layout por conta e consulta e controla os terminais de syslog e telemetria. Ao recompilar, `ALL_BITS` passa a incluir `DISPLAY_VIEW` e `TERMINAL_VIEW`. Para manter a máscara anterior use `LEGACY_ALL_BITS` ([guia Java](java/README.md#layout-e-terminais-na-v330-pro)).
- **Gestão de usuários:** criação, remoção, reset de senha (com entrega única em `creds`), máscara de permissões por bits, mudança de permissões sem recriar a conta (firmware v3.1.0-pro) e definição/remoção de PIN do painel respeitando a política ativa (`pin_min`, `pin_max`, `pin_kb`, `pin_alpha`). A conta de serviço é a `server`, que a v3.1.0-pro já traz em todo aparelho ([MANUAL §2](docs/MANUAL.md#a-conta-de-serviço-no-simut)).
- **Troca de senha:** suporte ao fluxo obrigatório (`/api/force_chpass`) e voluntário (`/api/login_chpass`), tratando automaticamente a diferença entre HTTP (SHA-256 hex em Latin-1) e HTTPS (texto puro UTF-8).
- **Sensores, alarmes e manutenção:** leitura de slots e leituras em tempo real, renomeação segura de sensores (`name` sem alterar `hwId`, com espera de reboot e reconexão), além de edição ao vivo de limites de alarme e janelas de manutenção.
- **Equalização Servidor ↔ Display:** uso do cabeçalho `X-SIMUT-Cfg` (CRC-32 da configuração) e da 2ª linha de alarmes para manter o estado do servidor sincronizado com o que o display exibe.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/login-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/login.svg">
  <img src="docs/images/login.svg" alt="Sequência do login do SimutClient no aparelho SIMUT: GET /api/login_init devolve o nonce e o serial, POST /api/login envia o usuário, o SHA-256 da senha e o nonce, o aparelho responde com o cookie SIMUTSESS, as chamadas seguintes mandam Authorization: Bearer, e close() encerra a sessão com GET /logout." width="832">
</picture>

O login do `SimutClient` no aparelho: o `nonce` e o serial, o SHA-256 da senha, a sessão `SIMUTSESS` e o logout. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/chamada-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/chamada.svg">
  <img src="docs/images/chamada.svg" alt="Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException." width="832">
</picture>

O caminho de uma chamada do `SimutClient`: a trava do aparelho, o login quando falta sessão, o envio com prazo e teto, o novo login quando a sessão é recusada e a espera do `Retry-After`. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/equalizacao-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/equalizacao.svg">
  <img src="docs/images/equalizacao.svg" alt="Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação." width="832">
</picture>

A equalização: o `X-SIMUT-Cfg` do `POST` mostra se a configuração mudou, e só então o `SimutClient` lê o aparelho e o backend grava o estado no PostgreSQL. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

## Estrutura do repositório

| Diretório / Arquivo | Papel |
|---|---|
| [`openapi/`](openapi/README.md) | Contrato OpenAPI 3.1 (YAML) + validador local |
| [`simulator/`](simulator/README.md) | Simulador local do SIMUT (Python stdlib + Docker) para desenvolvimento e testes sem placa física |
| [`java/`](java/README.md) | SDK em Java sem dependências externas (Java 17+ bytecode, pronto para Java 21 / Tomcat 11) |
| [`examples/`](examples/tomcat11-postgresql/README.md) | Backend de exemplo no ambiente suportado (Tomcat 11, Java 21, PostgreSQL): webhooks, equalização e API para o React, provado ponta a ponta por `run_e2e.py` |
| [`lab/`](lab/README.md) | Laboratório local: painel web e servidor Java de demonstração que usam o SDK contra dois simuladores, sem Tomcat, banco ou placa |
| [`tools/`](tools/ci_local.py) | Portões de qualidade locais, testes de mutação, paridade SHA-256 e `ci_local.py` |
| [`docs/`](docs/README.md) | Índice de documentação (*Living* / *Snapshot*) e registro de verificações ([`VERIFICATION.md`](docs/VERIFICATION.md)) |

## Validação local (CI completo)

```bash
python3 -m pip install -r tools/requirements-ci.txt   # PyYAML e jsonschema, uma vez
python3 tools/ci_local.py
```

Os 11 portões rodam com um JDK 21, o Java do ambiente suportado: o `ci_local.py` procura um em `SIMUT_JDK21_HOME`, `JAVA_HOME`, no `javac` do `PATH`, em `/usr/lib/jvm`, no SDKMAN e em `~/.local/opt`, e sem ele a rodada reprova (no Ubuntu, `sudo apt install openjdk-21-jdk maven`). O portão 0 usa `uv` (`uvx`) para rodar `ruff` e `mypy` em versão fixa, o portão 9 usa Node.js 20+ para validar o JavaScript do laboratório, e o portão 10 usa o Maven para conferir o build de release reproduzível e o exemplo. O GitHub Actions roda o mesmo `ci_local.py` a cada push ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)), e uma tag `v*` publica a versão ([`.github/workflows/release.yml`](.github/workflows/release.yml)).

## Governança e Licença

- Regras de desenvolvimento: [`AGENTS.md`](AGENTS.md) · [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`SECURITY.md`](SECURITY.md) · [`CHANGELOG.md`](CHANGELOG.md)
- Falha de segurança: relate pelo formulário privado do GitHub, como diz o [`SECURITY.md`](SECURITY.md#reportando-vulnerabilidades), nunca numa issue pública.
- Distribuído sob a licença [MIT](LICENSE).
