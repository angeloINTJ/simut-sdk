# Verificação (`VERIFICATION.md`)

**Classificação:** Living · **Última atualização:** 2026-12-26

Este documento registra apenas o que foi **efetivamente executado e medido**, separando explicitamente o que rodou no **simulador local** do que rodou em **hardware físico SIMUT**.

Os commits citados aqui são do histórico anterior a 2026-12-10, que citava o firmware fechado e ficou guardado pelo mantenedor, fora do repositório público. O histórico público recomeça num commit só, com os mesmos arquivos do último commit daquele histórico.

## Status geral (2026-12-26)

| Ambiente | Estado | Observação |
|---|---|---|
| **Release 0.3.0 (preparação)** | **APROVADO no simulador e E2E local em 2026-12-26** (bancada física pendente) | Compatibilidade com o `simut-pro v3.2.6-pro` (incluindo `v3.2.5-pro`): novos `SimutClient.getSensorDetail(int)` / `SensorDetail`, `DeviceStatus.mcuTempC()` (com construtor de compatibilidade) e `SimutClient.triggerTelemetrySync()`; contrato OpenAPI (`56` schemas, `393/393` mutantes), simulador (`3.2.6-pro` padrão, `128` testes), suíte Java nas cinco versões (`3.2.6-pro`, `3.2.4-pro`, `3.1.1-pro`, `3.1.0-pro` e `3.0.4-pro`), `run_e2e.py` (175/175 no PostgreSQL 16.16 e 18.7), `release_notes.py 0.3.0` e `ci_local.py` (11/11 após isolar portas em `test_s5`) verdes ([detalhes](#preparação-da-030-2026-12-26-host-e-simulador)) |
| **Release 0.2.3 (preparação)** | **APROVADO no simulador, no E2E local e nas duas placas físicas (Pico W e Pico 2 W) em 2026-12-20** | Compatibilidade com o `simut-pro v3.2.4-pro` (sem mudança na API pública Java); contrato, Javadoc, simulador (`3.2.4-pro` padrão), suíte Java nas quatro versões (`3.2.4-pro`, `3.1.1-pro`, `3.1.0-pro` e `3.0.4-pro`), `run_e2e.py` (175/175 no PostgreSQL 16.16 e 18.7), bancadas físicas completas no Pico W `E6642815E34C1824` e no Pico 2 W `6A73539D612923CA`, `release_notes.py 0.2.3` e `ci_local.py` (11/11) verdes ([detalhes](#preparação-da-023-2026-12-20-host-e-simulador)) |
| **Release 0.2.2 (preparação local)** | **APROVADO no simulador e E2E local em 2026-12-17** (tag local `v0.2.2`, sem push; bancada física pendente) | 33 issues da auditoria corrigidas; `ci_local.py` (11/11) e `run_e2e.py` (175/175 no PostgreSQL 16 e 18) verdes ([detalhes](#preparação-da-022-2026-12-17-host-e-simulador)) |
| **Compatibilidade com a v3.1.1-pro** (desde a 0.2.1) | **APROVADO no simulador e na Pico 2 W em 2026-12-13** | A v3.1.1-pro não muda nenhuma rota, campo ou resposta da API; o simulador a reproduz por padrão, e a suíte de integração Java passa nas três versões ([detalhes](#compatibilidade-com-a-v311-pro-2026-12-13-host-e-simulador)). Na Pico 2 W, a bancada completa passou, com o exemplo, e a carga que a reiniciava na v3.1.0-pro não a reiniciou ([bancada](#medições-na-bancada-física-2026-12-13-pico-2-w-v311-pro)) |
| **Compatibilidade com a v3.1.0-pro** (desde a 0.2.0) | **APROVADO no simulador e na Pico W em 2026-12-12** | Contrato, simulador e SDK descrevem a v3.1.0-pro e a v3.0.4-pro, e a suíte de integração Java passa contra o simulador nas duas ([detalhes](#compatibilidade-com-a-v310-pro-2026-12-12-host-e-simulador)). Na Pico W com a v3.1.0-pro, as suítes de bancada passaram por HTTP e por HTTPS, e a flash foi restaurada byte a byte ([bancada](#medições-na-bancada-física-2026-12-12-pico-w-v310-pro)) |
| **CI no GitHub (`ci.yml`)** | **APROVADO em 2026-12-13** | 11/11 portões no `8571f7f`, nenhum pulado: em 6 min 42 s no push do ramo e em 7 min 23 s no da `main`; a checagem `ci_local` é obrigatória na `main` ([detalhes](#publicação-da-021-2026-12-13)) |
| **Release 0.2.1** | **PUBLICADA em 2026-12-13** | No Maven Central (`io.github.angelointj:simut-sdk:0.2.1`, servida a partir das 22:08:24Z) e no GitHub: os JARs são os mesmos bytes nos dois, as assinaturas conferem com a chave baixada do servidor de chaves, as atestações conferem com o `gh attestation verify`, e um projeto novo baixa, compila e roda ([detalhes](#publicação-da-021-2026-12-13)) |
| **Release 0.2.0** | **PUBLICADA em 2026-12-12** | No Maven Central (`io.github.angelointj:simut-sdk:0.2.0`, servida a partir das 21:53:56Z) e no GitHub: os JARs são os mesmos bytes nos dois, as assinaturas conferem com a chave baixada do servidor de chaves, e um projeto novo baixa, compila e roda ([detalhes](#publicação-da-020-2026-12-12)). As atestações dos três JARs conferem com o `gh attestation verify` ([detalhes](#atestações-das-releases-2026-12-12-host)) |
| **Release 0.1.0** | **PUBLICADA em 2026-12-10** | No Maven Central (`io.github.angelointj:simut-sdk:0.1.0`, servida a partir das 18:58:18Z) e no GitHub: os JARs são os mesmos bytes nos dois, as assinaturas conferem com a chave baixada do servidor de chaves, e um projeto novo baixa, compila e roda ([detalhes](#publicação-da-010-2026-12-10)). As atestações dos três JARs conferem com o `gh attestation verify` ([detalhes](#atestações-das-releases-2026-12-12-host)) |
| **Pipeline local (`python3 tools/ci_local.py`)** | **APROVADO** | 11/11 portões com o JDK 21.0.13.1 primeiro no `PATH`: no commit da 0.2.1 (`8571f7f`, 2026-12-13), na árvore de trabalho e numa cópia limpa, em 309 s e 327 s ([detalhes](#publicação-da-021-2026-12-13)); no `e042e95`, o ramo da v3.1.1-pro, numa cópia limpa, em 310 s ([detalhes](#compatibilidade-com-a-v311-pro-2026-12-13-host-e-simulador)); no `e99a60b`, a correção da suíte depois da 0.2.0, numa cópia limpa, em 289 s ([detalhes](#suíte-de-integração-com-outro-uid-2026-12-12-host-e-simulador)); e no commit da 0.2.0 (`1ff9641`, 2026-12-12), na árvore de trabalho e numa cópia limpa, em 287 s cada ([detalhes](#publicação-da-020-2026-12-12)). O teste `s16` do laboratório falhou uma vez em quatro execuções da suíte em 2026-12-09, com os scripts inalterados, e segue sem causa conhecida. Desde então passou em todas as execuções com registro: 8 locais em 2026-12-10, e 13 locais e 6 no GitHub em 2026-12-12, até a publicação da 0.2.0, e de novo no `e99a60b`. Em 2026-12-13 falhou mais uma vez, no `25f5a70`, com o ruff e o mypy rodando ao mesmo tempo na máquina; repetido sozinho no mesmo commit, passou 3 de 3, e passou nas outras 5 execuções do ramo |
| **Bancada física (Pico W `E6642815E34C1824`)** | **APROVADO em 2026-12-20, na v3.2.4-pro** | Firmware `3.2.4-pro` (`release`) em `192.168.3.24:8080`, com o código da `0.2.3`: verificação, DS18B20 pareado em `commit_all` com reinício, revisão (`5b` não exercitado), limites de alarme 9 de 9, toque (HTTP e HTTPS), NTP `503`, senha atual de 64 caracteres em HTTPS, suíte HTTPS completa (`0`–`7`), paridade do contrato (11/11 HTTP e 12/12 HTTPS) e exemplo Tomcat 11 + PostgreSQL 18.7 contra a placa; flash restaurada byte a byte ([detalhes](#compatibilidade-com-a-v324-pro-2026-12-20-hardware-e-simulador)). Sessões anteriores (`3.0.4-pro`, `3.1.0-pro`) estão mais abaixo |
| **Bancada física (Pico 2 W `6A73539D612923CA`)** | **APROVADO em 2026-12-20, na v3.2.4-pro** | Firmware `3.2.4-pro` (`releasetwo`) em `192.168.3.33:8080`, com o código da `0.2.3`: verificação, DS18B20 pareado em `commit_all` com reinício, revisão (`5b` não exercitado), limites de alarme 9 de 9, toque (HTTP e HTTPS), NTP `503`, senha atual de 64 caracteres em HTTPS, suíte HTTPS completa (`0`–`7`), paridade do contrato (11/11 HTTP e 13/13 HTTPS) e exemplo Tomcat 11 + PostgreSQL 18.7 contra a placa; flash de 4 MiB restaurada byte a byte ([detalhes](#compatibilidade-com-a-v324-pro-2026-12-20-hardware-e-simulador)). Sessões anteriores (`3.1.0-pro`, `3.1.1-pro`) estão mais abaixo |
| **Exemplo Tomcat 11 + PostgreSQL** | **APROVADO em 2026-12-13** | `run_e2e.py` com o simulador na v3.1.1-pro, o padrão novo: 155/155 em 2026-12-13 ([detalhes](#compatibilidade-com-a-v311-pro-2026-12-13-host-e-simulador)). Contra a Pico 2 W com a v3.1.1-pro, 13 de 13, depois que o passo 7 do README passou a mandar `t_mode` e `a_mode` `0` ([detalhes](#medições-na-bancada-física-2026-12-13-pico-2-w-v311-pro)). Em 2026-12-12, `run_e2e.py` com o simulador na v3.1.0-pro: 155/155 checagens no Tomcat 11.0.30 com JDK 21.0.13.1, PostgreSQL 16.16 e 18.7, com três ciclos de undeploy e redeploy em cada; na v3.0.4-pro, 78/78 com o PostgreSQL 18.7. Contra a Pico W com a v3.1.0-pro, 13 de 13 ([detalhes](#medições-na-bancada-física-2026-12-12-pico-w-v310-pro)); com a v3.0.4-pro, 13 de 13 em 2026-12-10 ([detalhes](#medições-na-bancada-física-2026-12-10-pico-w-candidata-010)) |
| **Figuras da documentação** | **APROVADO em 2026-12-10** | Quatro figuras desenhadas por `tools/diagramas.py` a partir do código, em 70 lugares de 8 documentos; o portão 8 refaz cada uma, compara o texto e confere cada lugar ([detalhes](#figuras-desenhadas-pelo-código-2026-12-10-host)) |
| **Build Maven** | **APROVADO** | Maven 3.9.16 com o JDK 21.0.13.1 do ambiente suportado (2026-12-09, offline, 3 s) e com o JDK 17.0.21.1 (`de7712d`), cada um apontado por `JAVA_HOME`; o `pom.xml` usa as flags do CI |
| **Assinatura com a chave de release** | **APROVADO em 2026-12-10** | `7B15 AC1A 4822 C9CE 9370  FA39 DA33 3BAE BAC5 64BA`: com a chave e a senha só pelo ambiente, como no CI, o `mvn -Prelease verify` assinou os 4 arquivos, e a chave baixada do `keyserver.ubuntu.com` num chaveiro vazio conferiu os 4 ([detalhes](#preparação-da-010-2026-12-10-host)) |
| **shellcheck** | **APROVADO** | 0.11.0, 0 achados em `java/build_and_test.sh`, `lab/start_lab.sh` e `lab/stop_lab.sh` (de novo em `de7712d`) |
| **Imagem Docker do simulador** | **APROVADO em 2026-12-13** | Docker 29.1.3 e Compose 2.40.3, com a imagem refeita do código da 0.2.1: a `simut-1` roda a v3.1.1-pro e a `simut-2` a v3.0.4-pro, os dois contêineres rodam como `simut` (uid 10001), publicam só em `127.0.0.1` e recusam conexão pelo IP de rede. O contrato confere contra os dois, e a suíte Java passa contra a `simut-1` e, desde a correção do UID, direto contra a `simut-2` ([detalhes](#publicação-da-021-2026-12-13)) |

### O que ainda não rodou

- **Bancada física na `0.3.0` (`v3.2.6-pro`):** todas as validações da `0.3.0` até agora rodaram no **simulador local** e no **E2E local**; falta rodar a bancada em Pico W e Pico 2 W com `v3.2.6-pro` (incluindo `GET /api/status?sensor=`, `sys.mcut`, `tot > 0` em sensores saudáveis não-DS18B20 e `tools/bench_openapi_parity.py`) antes de publicar a tag `v0.3.0`.
- **Janela de teste pós-OTA no Pico 2 W (`v3.2.4-pro`):** as duas placas físicas (Pico W `E6642815E34C1824` e Pico 2 W `6A73539D612923CA`) passaram pela bancada completa na `v3.2.4-pro`. O estado transitório `503 {"error":"Updating — try again shortly."}` com `Retry-After: 60` (gravação retida durante a janela pós-OTA no Pico 2 W) permanece validado apenas no simulador e nos testes de integração Java, pois as chaves de assinatura OTA ficam offline.
- **Bancada física na 0.2.2:** todas as validações da 0.2.2 até agora rodaram no **simulador local** e no **E2E local**; nenhuma placa SIMUT física foi testada após as 33 correções da auditoria de 2026-12-16.

- **A v3.1.1-pro na Pico W:** a bancada da v3.1.1-pro rodou só na Pico 2 W, que era a placa reiniciada pelo watchdog na v3.1.0-pro ([detalhes](#medições-na-bancada-física-2026-12-13-pico-2-w-v311-pro)). A Pico W segue provada na v3.1.0-pro, em 2026-12-12 ([detalhes](#medições-na-bancada-física-2026-12-12-pico-w-v310-pro)).
- **O exemplo Tomcat 11 + PostgreSQL no pacote `tomcat11` do Ubuntu:** os arneses usam o tarball da Apache ([detalhes](#exemplo-tomcat-11--postgresql-2026-12-09-host-e-simulador)).
- **As correções da revisão de 2026-12-10, uma a uma, na placa:** o prazo e o teto das respostas, o fechamento em paralelo, a recusa de redirecionamento e a recusa de um serial diferente foram provados contra aparelhos falsos ([detalhes](#preparação-da-010-2026-12-10-host)). Na placa rodou o caminho feliz: as suítes e o exemplo rodaram com elas no código, e o exemplo, que cadastra a placa pelo serial, entrou com a conferência ligada.
- **As correções da segunda e da terceira revisão e da revisão do ramo (2026-12-09), uma a uma, na placa, fora os limites de alarme:** provadas contra o simulador, aparelhos falsos e o código-fonte do firmware ([segunda](#segunda-revisão-2026-12-09-host-e-simulador), [terceira](#terceira-revisão-2026-12-09-host-e-simulador)); na placa rodaram as suítes de bancada, por último com o código da 0.1.0 ([detalhes](#medições-na-bancada-física-2026-12-10-pico-w-candidata-010)). Os limites de alarme foram medidos na placa um a um ([detalhes](#medições-na-bancada-física-2026-12-09-pico-w-limites-de-alarme)).
- **Queda de 30 ms com outro cliente esperando** (`REVIEW 5b`): nenhuma execução na placa reproduziu a corrida; tanto em 2026-12-10 (`3.0.4-pro`) quanto em 2026-12-20 (`3.2.4-pro`), 40 de 40 POSTs puros e 40 de 40 pelo SDK passaram, sem erro do segundo cliente. O reenvio nesse caminho segue provado só no servidor de teste; a queda por ociosidade (5 s), essa sim, foi reproduzida na placa, por HTTP e por HTTPS.

## Preparação da 0.3.0 (2026-12-26, host e simulador)

Preparação da versão `0.3.0` no ramo `feat/simut-pro-3.2.6-sdk-0.3.0`, com suporte completo ao simut-pro `v3.2.6-pro` (incluindo as mudanças da `v3.2.5-pro`). Validada exclusivamente no **simulador local** e no **E2E local**; a bancada física em Pico W e Pico 2 W com `v3.2.6-pro` fica pendente antes da tag `v0.3.0`.

- **Tamanho dos JARs (JDK 21.0.13.1, Maven 3.9.16, `outputTimestamp` `2026-12-26T00:00:00Z`):** `build_and_test.sh` gera `simut-sdk-0.3.0.jar` com `65.859 B` (37 entradas, SHA-256 `ce86add5b19ed314…`); o build de release (`mvn -Prelease -Dgpg.skip=true -DskipTests clean package`) gera `simut-sdk-0.3.0.jar` com `76.793 B` (42 entradas, SHA-256 `12a3c2f12964390d…`), `simut-sdk-0.3.0-sources.jar` com `58.372 B` (29 entradas, SHA-256 `38654343c608394c…`) e `simut-sdk-0.3.0-javadoc.jar` com `294.880 B` (104 entradas, SHA-256 `7f3ccdd2501d6b0e…`).
- **Exemplo Tomcat 11 + PostgreSQL (`run_e2e.py --firmware 3.2.6-pro --postgres 16 18`):** **175/175 checagens PASS** em `156 s` (Tomcat 11.0.30, JDK 21.0.13.1, PostgreSQL 16.16 e 18.7, 3 ciclos de undeploy/redeploy em cada).
- **Notas da release (`python3 tools/release_notes.py 0.3.0`):** saída `0`, seção `0.3.0` extraída.
- **Isolamento de `test_s5` em `lab/test_lab.py`:** a primeira rodada de `ci_local.py` passou `10/11` portões; apenas `test_s5_stop_lab_espera_a_trava_de_um_start_ou_stop_em_andamento` falhou por haver um laboratório pré-existente nas portas padrão `8090`/`18081`/`18082`. O teste passou a usar `ports_env()`, fechando `73/73 OK` sem encerrar o laboratório do host.

## Preparação da 0.2.3 (2026-12-20, host e simulador)

Preparação da versão `0.2.3` com suporte ao simut-pro `v3.2.4-pro`, validado nas duas placas físicas ([detalhes](#compatibilidade-com-a-v324-pro-2026-12-20-hardware-e-simulador)), no simulador e no E2E local.

- **Tamanho do JAR (JDK 21.0.13.1, Maven 3.9.16, `outputTimestamp` `2026-12-20T00:00:00Z`):** `build_and_test.sh` gera `simut-sdk-0.2.3.jar` com `59.091 B` (33 entradas, SHA-256 `57ea3a770969529e…`); o build de release (`mvn -Prelease -Dgpg.skip=true -DskipTests clean package`) gera `simut-sdk-0.2.3.jar` com `69.395 B` (38 entradas, SHA-256 `218c95a662c1a68e…`), `simut-sdk-0.2.3-sources.jar` com `54.902 B` (28 entradas, SHA-256 `ecffe1f70f29e607…`) e `simut-sdk-0.2.3-javadoc.jar` com `264.430 B` (96 entradas, SHA-256 `b1e878b5497ecbb8…`).
- **Notas da release (`python3 tools/release_notes.py 0.2.3`):** saída `0`, seção `0.2.3` extraída.

## Compatibilidade com a v3.2.4-pro (2026-12-20, hardware e simulador)

O simut-pro `v3.2.4-pro` saiu em 2026-12-20 (substituindo as versões intermediárias não publicadas ou canceladas da série `3.2.x`). Esta seção separa explicitamente o que rodou em **hardware físico** (Pico W `E6642815E34C1824`, `SIM0025`, `192.168.3.24:8080`, e Pico 2 W `6A73539D612923CA`, `simuttft`, `192.168.3.33:8080`) do que rodou no **simulador local** e no **E2E local**.

- **Comparação da API:** sem mudança de rotas, schemas JSON, autenticação, conta `server`, ação `perm`, webhooks ou TLS 1.2 que exija alteração na API pública Java do SDK. Três comportamentos observáveis mudaram em relação à `v3.1.1-pro`:
  1. durante a janela de teste pós-OTA no Pico 2 W (gravação retida até a atualização ser confirmada), `POST /api/commit_all` sem `_dry=1` nem `_nosave=1` responde `503 {"error":"Updating — try again shortly."}` com `Retry-After: 60` (antes respondia `500 {"error":"save failed"}`);
  2. `503 {"error":"no memory"}` (sem `Retry-After`) agora pode ocorrer em qualquer `POST /api/commit_all`, não apenas em `_dry=1` ou `_nosave=1`;
  3. alterações em `slots` (ou `calib`) em `POST /api/commit_all` passam a sincronizar `name` e `hwId` em `/calib.csv` para sondas DS18B20 pareadas (ainda com reinício; `POST /api/calib` segue sendo a única rota ao vivo sem reinício).
- **Contrato, Javadoc e simulador:** atualizados `openapi/simut-api.yaml`, `openapi/README.md`, `tools/test_openapi_prose.py`, Javadoc de `SimutClient` (`MAX_RETRY_AFTER_SEC`, `renameSensors` e `isTransientBusy`), `CHANGELOG.md` (`[Não publicado]`) e `docs/MANUAL.md`. O simulador passa a reproduzir `3.2.4-pro` por padrão (mantendo `3.1.1-pro`, `3.1.0-pro` e `3.0.4-pro`), ganhou `POST /_sim/trial_hold?active=0|1` e `trial_hold` em `GET /_sim/state`, e passou a sincronizar `_calib_names_by_rom` em `commit_all` (`slots`/`calib`) a partir da `v3.2.4-pro`. `simut-1` no Docker Compose passou para `3.2.4-pro`, `run_e2e.py` passou a aceitar `--firmware 3.2.4-pro` e `java/build_and_test.sh` roda a suíte de integração Java nas quatro versões com UIDs distintos.
- **Bancada física (Pico W `E6642815E34C1824`, `SIM0025`, firmware `3.2.4-pro` `release`, 2026-12-20):**
  - **Backup e restauração:** backup duplo de 2 MiB (`2.097.152` B) idêntico em BOOTSEL antes da gravação (SHA-256 `6861eb8ef3dbe27a…`); `v3.2.4-pro` inicializou em `18.635 ms` por HTTP. Ao final, a flash original foi regravada com `picotool -F`, relida ainda em BOOTSEL e conferida `cmp` e SHA-256 100% idêntica antes do boot (`20.364 ms`).
  - **HTTP:** `SimutBenchVerificationTest` (`73.106 ms`, `ver=3.2.4-pro env=release cfg=ABD5EB1F`, `perm` preservou o PIN e `users.perms`/`users.id`/`users.name` recusados); DS18B20 pareado em `commit_all` (`slots`, `slot=0`, `rom=283C217900000080`: `GELADEIRA` → `SDK Commit v324` persistiu após reboot em `22.899 ms` e foi restaurado via `renameSensorsLive`); `SimutBenchReviewTest` (`235.893 ms`, `5a`: corte por ociosidade em `4.999 ms`, puro `4/16`, SDK `20/0` com `14` reenvios; `5b`: não exercitado, puro `40/0` e SDK `40/0`); `SimutBenchAlarmLimitTest` (`9/9` em `13.507 ms`); `SimutBenchTouchTest` (`33.650 ms`, `503 -> 200` em `5.038 ms` com `1` reenvio de keep-alive, sem retentativa falhou em `15 ms`, toques contínuos falharam em `10.229 ms`); `bench_openapi_parity.py` (`11/11` em `1.295 ms`, `POST /api/calib` pulado com `ntp != 0`).
  - **Exemplo Tomcat 11.0.30 + PostgreSQL 18.7 contra o Pico W real:** auth Bearer (`401`/`401`/`200`), telemetria (`reboot` em `19,1 s`), `1.696` leituras, `16` sensores, `2` usuários, equalização `X-SIMUT-Cfg` (`cfg_crc=BF319C7D`, `firmware_version=3.2.4-pro`), round-trip `PUT .../sensors/0/alarms` (`[0.9, 1.0] -> [0.9, 1.5]` e restauração), manutenção `120 s`/`0 s` gerando `maint_on,maint_off` sem `alarm_lim`, e undeploy limpo (`loaders_up=1 -> loaders_after=0`, `sdk_threads=0`, `severe=0`, `leak_warnings=0`).
  - **HTTPS (certificado EC P-256 com SAN IP, boot em `20.716 ms`, HTTP puro recusado):** `SimutBenchHttpsTest` (`255.163 ms`, passos `0`–`7` aprovados; `HTTPS 7`: corte por ociosidade em `4.999 ms`, puro `5/15`, SDK `20/0` com `18` reenvios); `SimutBenchTouchTest` por HTTPS (`35.429 ms`, `503 -> 200` em `5.561 ms` com `1` reenvio de keep-alive, sem retentativa falhou em `21 ms`, toques contínuos falharam em `10.240 ms`); senha atual de `64` caracteres em `changePassword` por HTTPS aceita, login confirmado e senha restaurada; com DNS apontado para `192.0.2.1`/`192.0.2.2` (`reboot` em `44,4 s`, `ntp=0` em 3 leituras de `46,6 s` a `53,8 s`), `SimutBenchNtpTest` por HTTPS (`8.778 ms`, `503` sem `Retry-After` em `19 ms`) e `bench_openapi_parity.py` por HTTPS (**`12/12`** em `7.661 ms`, incluindo `POST /api/calib -> HTTP 503`).
- **Bancada física (Pico 2 W `6A73539D612923CA`, `simuttft`, firmware `3.2.4-pro` `releasetwo`, 2026-12-20):**
  - **Backup e restauração:** entrada em BOOTSEL via toque de 1200 baud com queda de DTR (`ID 2e8a:000f`); backup duplo de 4 MiB (`4.194.304` B) idêntico (SHA-256 `d0a1014308316615…`); `v3.2.4-pro` gravada na partição A (`-p 0`) inicializou em `17.045 ms` por HTTP. Ao final, a flash original foi regravada com `picotool load --ignore-partitions -F`, relida ainda em BOOTSEL e conferida `cmp` e SHA-256 100% idêntica antes do boot (`22.411 ms`).
  - **HTTP:** `SimutBenchVerificationTest` (`62.069 ms`, `ver=3.2.4-pro env=releasetwo cfg=C63D41A9`, `perm` preservou o PIN e `users.perms`/`users.id`/`users.name` recusados); DS18B20 pareado em `commit_all` (`slots`, `slot=0`, `rom=283C217900000080`: `GELADEIRA` → `SDK Commit v324` persistiu após reboot em `21.148 ms` e foi restaurado via `renameSensorsLive`); `SimutBenchReviewTest` (`232.485 ms`, `5a`: corte por ociosidade em `5.001 ms`, puro `8/12`, SDK `20/0` com `15` reenvios; `5b`: não exercitado, puro `38/2`, SDK `40/0` com `0` reenvios e `0` erros no segundo cliente); `SimutBenchAlarmLimitTest` (`9/9` em `10.652 ms`); `SimutBenchTouchTest` (`31.464 ms`, `503 -> 200` em `5.032 ms` com `1` reenvio de keep-alive, sem retentativa falhou em `9 ms`, toques contínuos falharam em `10.196 ms`); `bench_openapi_parity.py` (`11/11` em `633 ms`, `POST /api/calib` pulado com `ntp != 0`).
  - **Exemplo Tomcat 11.0.30 + PostgreSQL 18.7 contra o Pico 2 W real:** auth Bearer (`401`/`401`/`200`), telemetria (`reboot` em `14,2 s`), `1.136` leituras, `16` sensores, `3` usuários, equalização `X-SIMUT-Cfg` (`cfg_crc=9ADA5E43`, `firmware_version=3.2.4-pro`), round-trip `PUT .../sensors/0/alarms` (`[38.5, 38.6] -> [38.5, 39.1]` e restauração), manutenção `120 s`/`0 s` gerando `alarm,maint_on,maint_off,alarm` sem `alarm_lim`, e undeploy limpo (`loaders_up=1 -> loaders_after=0`, `sdk_threads=0`, `severe=0`, `leak_warnings=0`).
  - **HTTPS (certificado EC P-256 com SAN `IP:192.168.3.33`, boot em `16.101 ms`, HTTP puro recusado):** `SimutBenchHttpsTest` (`233.264 ms`, passos `0`–`7` aprovados; `HTTPS 7`: corte por ociosidade em `5.001 ms`, puro `4/16`, SDK `20/0` com `15` reenvios); `SimutBenchTouchTest` por HTTPS (`32.556 ms`, `503 -> 200` em `5.391 ms` com `1` reenvio de keep-alive, sem retentativa falhou em `13 ms`, toques contínuos falharam em `10.213 ms`); senha atual de `64` caracteres em `changePassword` por HTTPS aceita, login confirmado e senha restaurada; com DNS apontado para `192.0.2.1`/`192.0.2.2` (`reboot` em `43,5 s`, `ntp=0` em 3 leituras de `44,1 s` a `50,6 s`), `SimutBenchNtpTest` por HTTPS (`7.335 ms`, `503` sem `Retry-After` em `15 ms`) e `bench_openapi_parity.py` por HTTPS (**`13/13`** em `7.900 ms`, incluindo `POST /api/calib -> HTTP 429` e `HTTP 503`).
- **Exemplo Tomcat 11 + PostgreSQL (`run_e2e.py --firmware 3.2.4-pro --postgres 16 18`):** **175/175 checagens PASS** em `158 s` (Tomcat 11.0.30, JDK 21.0.13.1, PostgreSQL 16.16 e 18.7, com 3 ciclos de undeploy/redeploy em cada).
- **Pipeline local (`python3 tools/ci_local.py`):** **11/11 portões PASS** (soma dos portões `395 s`, JDK 21): `ruff 0.17.6` e `mypy 2.4.1` (31 arquivos), `scan_secrets` (111 arquivos, 0 segredos; 131/131 mutantes/controles), OpenAPI (`16 operações`, `49 schemas` + 22 inline, 64 positivos, 100 negativos, 53 regras, `373/373` mutantes, 23/23 controles), simulador (`110` testes sem warnings em `75,99 s`), suíte Java (`-Werror`) nas quatro versões (`125,29 s`), paridade SHA-256, `check_docs_index` (14 arquivos `.md`, 431 links e 128 âncoras, 0 achados; 37/37 mutantes/controles), autotestes de `tools/` (`266` testes em `68,16 s`), laboratório (`73` testes em `93,96 s`) e build Maven de release reproduzível (3 JARs idênticos byte a byte em dois builds).

## Preparação da 0.2.2 (2026-12-17, host e simulador)

Preparação local da versão `0.2.2` após a correção das 33 issues da auditoria de 2026-12-16 (sem push, aguardando cota do GitHub Actions e eventual bancada em placa física).

- **Tamanho do JAR (JDK 21.0.13.1, Maven 3.9.16):** `build_and_test.sh` gera `simut-sdk-0.2.2.jar` com `59.087 B` (33 entradas, SHA-256 `32369aa2b0d735bc…`); o build de release (`mvn -Prelease -Dgpg.skip=true -DskipTests package`) gera `simut-sdk-0.2.2.jar` com `69.394 B` (38 entradas, SHA-256 `713fda6db4e6a5b8…`), `simut-sdk-0.2.2-sources.jar` com `54.754 B` (28 entradas, SHA-256 `ff3247c3cb70464d…`) e `simut-sdk-0.2.2-javadoc.jar` com `264.383 B` (96 entradas, SHA-256 `78019bf36a2a6a9f…`).
- **Portões locais (`python3 tools/ci_local.py`):** **11/11 portões PASS** em `336 s` (JDK 21.0.13.1, `ruff`/`mypy`, `373/373` mutantes OpenAPI, simulador `90` testes sem warnings, suítes Java nas versões `3.1.1-pro`/`3.1.0-pro`/`3.0.4-pro`, `14` arquivos `.md` com `427` links e `125` âncoras, laboratório `73` testes incluindo JS/Node e build Maven reproduzível).
- **Exemplo Tomcat 11 + PostgreSQL (`run_e2e.py --postgres 16 18`):** **175/175 checagens PASS** em `154 s` (Tomcat 11.0.30, JDK 21.0.13.1, PostgreSQL 16.16 e 18.7, com 3 ciclos de undeploy/redeploy em cada).
- **Notas da release (`python3 tools/release_notes.py 0.2.2`):** saída `0`, seção `0.2.2` extraída com links absolutos para `v0.2.2`.

## Publicação da 0.2.1 (2026-12-13)

Do commit da release ao Maven Central, com o commit `8571f7f` e a tag `v0.2.1`. As conferências do lado de quem baixa rodaram nesta máquina (Temurin 21.0.13.1+2, Maven 3.9.16), com os arquivos baixados do GitHub e do Central.

- **Portões antes do push:** 11/11 no `8571f7f`, na árvore de trabalho (309 s) e numa cópia limpa (327 s).
- **Imagem Docker do simulador, refeita antes da tag:** com Docker 29.1.3 e Compose 2.40.3, `docker compose up --build` subiu a `simut-1` na v3.1.1-pro e a `simut-2` na v3.0.4-pro, como diz o `GET /_sim/state` de cada uma. Os processos rodam com o uid 10001, as portas escutam só em `127.0.0.1:18081` e `127.0.0.1:18082`, e a conexão pelo IP da rede foi recusada. O `tools/bench_openapi_parity.py` conferiu 11 de 11 respostas com o contrato em cada uma. A suíte de integração Java passou contra a `simut-1` na v3.1.1-pro e contra a `simut-2` na v3.0.4-pro, com o UID dela; avisada de que a `simut-2` rodava a v3.1.1-pro, parou na conferência da versão (`The simulator must run as 3.1.1-pro, got 3.0.4-pro`). Contêineres e imagens removidos ao fim.
- **CI no GitHub:** o push do ramo `compat/simut-pro-3.1.1` (execução `49166795169`) e o da `main`, de `c9a3a0c` a `8571f7f` (10 commits, avanço direto do ramo; execução `49167561116`), passaram nos 11 portões, nenhum pulado, em 6 min 42 s e 7 min 23 s.
- **Tag e workflow de release:** a tag anotada `v0.2.1` (objeto `d9bd8d3`, no `8571f7f`) disparou o `release.yml` (execução `49168371898`), que levou 6 min 24 s com o Temurin 21.0.13+2 e o Python 3.14.10. Ele conferiu a tag contra o `pom.xml` e passou nos 11 portões em 5 min 50 s. O `mvn -Prelease deploy`, em 13 s com o envio e a espera da validação, mandou ao Portal os três JARs, o pom e as quatro assinaturas (implantação `ba71bf2b-9e39-4c56-bc1e-e425c20dee93`), e o Portal os validou às 21:54:49Z. A release no GitHub saiu às 21:54:55Z, com 7 arquivos.
- **Release no GitHub, conferida como quem baixa:**
  - com os comandos do [`SECURITY.md`](../SECURITY.md#conferir-o-que-você-baixou), o `sha256sum --check` deu `OK` nos três JARs;
  - o `gpg --verify`, num chaveiro vazio só com a chave baixada do `keyserver.ubuntu.com`, deu `GOODSIG` nas três assinaturas, com a impressão digital `7B15…64BA`;
  - o `gh attestation verify` 2.107.0, com `--repo` e `--signer-workflow`, aprovou os três JARs: cada um com uma atestação de procedência SLSA, a referência `refs/tags/v0.2.1`, o commit da tag e o `release.yml` dessa tag como assinante. Os quatro controles negativos das [atestações](#atestações-das-releases-2026-12-12-host) foram recusados de novo.
- **Build reproduzível entre máquinas:** a tag montada aqui numa cópia limpa, com o `javac` 21.0.13.1, deu o JAR (`89c82c02eca395e4…`) e as fontes (`2967f32d68d3864d…`) iguais byte a byte aos do CI. O Javadoc diferiu (`d95326819e0ca752…` no CI, `a5637e5ad462939e…` aqui) em 1 de 85 arquivos, o `index-all.html`, em 7 linhas, a mesma diferença da 0.1.0 e da 0.2.0.
- **O tamanho do JAR:** o da release tem 68.942 B (38 entradas), e o que o `build_and_test.sh` monta, 58.643 B (33 entradas), medidos aqui antes da tag; o do CI saiu com os mesmos bytes do de release montado aqui.
- **Maven Central:** depois do **Publish** do mantenedor, o `repo1.maven.org` passou a servir o JAR às 22:08:24Z; numa consulta de minuto em minuto, ele dava `404` desde a primeira, às 21:55:22Z. Os 24 arquivos da versão (o JAR, as fontes, o Javadoc e o pom, cada um com o `.asc` e as somas `sha1`, `md5`, `sha256` e `sha512`) conferem: os JARs são os mesmos bytes da release do GitHub, o pom é o `java/pom.xml` da tag, as quatro somas de cada arquivo batem, e o `gpg --verify` com a chave do servidor deu `GOODSIG` nos quatro. O `maven-metadata.xml` dá `0.2.1` como `latest` e `release`, e lista a `0.1.0`, a `0.2.0` e a `0.2.1`.
- **Do lado de quem usa:** um projeto novo, só com o trecho de dependência do README e um repositório local vazio, baixou o `simut-sdk-0.2.1.jar` do Central (o `_remote.repositories` diz `central`). Ele compilou com `--release 17` e rodou, com o JDK 21.0.13.1, uma classe que carrega o `SimutClient` desse JAR e acha o `setUserPermissions(int, int)`.

## Medições na bancada física (2026-12-13, Pico 2 W, v3.1.1-pro)

- **Placa:** a Pico 2 W da bancada (`6A73539D612923CA`, nome `simuttft`), em `192.168.3.33:8080`. Antes, ela rodava a build da correção que o mantenedor gravou às 08:17, que ainda se anuncia como `3.1.0-pro`, e estava no ar havia mais de 9 h sem nenhuma queda da USB. A outra Pico da bancada não foi tocada: todo comando do `picotool` levou `--ser`, e o número USB dela não mudou a sessão inteira.
- **Imagem:** a `pico2_w_release` da tag `v3.1.1-pro`, compilada num clone separado do firmware. O `.bin` tem 1.038.500 B, o tamanho que o firmware registra para essa imagem, e ela se apresenta como `env=releasetwo` e `v=3.1.1-pro`.
- **Código do SDK:** o do ramo `compat/simut-pro-3.1.1` (`e042e95`). Antes da placa, `bash java/build_and_test.sh` passou as suítes do host, com a integração contra o simulador nas três versões.
- **Cópia e gravação:**
  - duas leituras da flash (4.194.304 B) idênticas, SHA-256 `7e03c564973cd7428819ececec65af9136f278197940392d162135d821ea3469`;
  - a imagem foi gravada só na partição A, com `picotool load -v -x -p 0`, em 14,7 s, com verificação;
  - a placa voltou em HTTP em 20,6 s e se anunciou pelo mDNS (`_simut._tcp`) como `ver=3.1.1-pro`.
- **`SimutBenchVerificationTest`:** passos 1 a 6b aprovados, com o CRC de configuração `D6A850A0` no início. No passo 1, o provisionamento da `server` pelo SDK; no passo 2b, a suíte reconheceu a v3.1.1-pro como da v3.1.0-pro em diante.
- **A carga que reiniciava a placa na v3.1.0-pro** (um login e uma leitura de `/api/status` a cada 5 s, com a conta `server`):
  - **por HTTP, 10 min:** 120 rodadas, todas com `200`; o `uptime` nunca voltou e avançou 595 s em 595 s de relógio;
  - **por HTTPS, 5 min:** 60 rodadas, todas com `200`; o `uptime` avançou 295 s em 295 s;
  - nenhuma queda da USB nas duas. Na v3.1.0-pro, a mesma carga por HTTP reiniciou a placa 2 vezes em 4 minutos ([detalhes](#medições-na-bancada-física-2026-12-12-pico-2-w-v310-pro-interrompida)).
  - A primeira tentativa por HTTPS não fez nenhum pedido à placa: o cliente da bancada não tinha as funções que o roteiro chama, e as 60 rodadas falharam nele. Corrigido o cliente, uma rodada avulsa respondeu `200` antes da carga valer.
- **A sessão inteira:** da gravação à restauração (46 min), a USB da placa caiu 5 vezes, cada uma num reinício que a bancada pediu: os dois do passo 6b (a troca de nome e a volta), o commit da telemetria na primeira execução do exemplo, a instalação do certificado e o commit do DNS. A placa não reiniciou por conta própria nenhuma vez.
- **`SimutBenchReviewTest`:** passos 1 a 4, 5a e 6 aprovados; o 5b não foi exercitado, como em todas as bancadas.
  - No passo 4, a chamada depois do ensaio com `reboot:true` levou 18 ms, contra 376 ms de uma chamada com login.
  - No passo 5a, a placa fechou a conexão ociosa aos 4.992 ms; 2 de 20 POSTs puros falharam, e 20 de 20 pelo SDK responderam, com 1 reenvio.
- **`SimutBenchAlarmLimitTest`:** 9 de 9 no slot 0, que voltou ao que era.
- **`SimutBenchTouchTest`, por HTTP:**
  - o toque fez o ensaio responder `503` com `Retry-After: 5` em 31 ms, e `200` de novo 5.027 ms depois;
  - com 3 retentativas, o SDK recebeu `[503, 200]` em 5.028 ms;
  - sem retentativas, desistiu em 12 ms com `SimutBusyException(retryAfter=5)`;
  - com um toque a cada 3 s, desistiu aos 10.045 ms.
- **Paridade OpenAPI (`tools/bench_openapi_parity.py`):** por HTTP com o relógio acertado, 11 de 11; por HTTPS com `ntp 0`, 13 de 13, com o `429` e o `503` de `/api/calib`.
- **Exemplo Tomcat 11 + PostgreSQL contra a placa**, com o Tomcat 11.0.30 e o JDK 21.0.13.1 no endereço da rede local, o PostgreSQL 18 e a conta de serviço `server`:
  - **Primeira execução, reprovada pelo README do exemplo:** a placa estava no modo personalizado nas duas linhas (`t_mode` e `a_mode` `2`), e o passo 7 não mudava o formato. Ela aceitou o destino novo, reiniciou uma vez (`reboot` `true`) e postou 7 vezes, e o webhook recusou cada `POST` com `400`: nada chegou ao banco.
  - **Correção:** o passo 7 agora manda também `"t_mode":0` e `"a_mode":0`, que o firmware aceita pelo `commit_all`, e diz o que conferir. A tabela de problemas diz que o webhook responde `415` ao corpo que não se declara JSON e `400` ao que se declara mas não é o array que ele lê.
  - **Terceira execução, só com o `t_mode` `0`:** a telemetria chegou (a placa reenviou o que tinha guardado: 100 leituras, em 48 `POST`s com `200`), mas a 2ª linha continuou no modo personalizado, e os 7 `POST`s dela receberam `400`: 10 de 13. A segunda execução não chegou a falar com a placa: a pasta de trabalho da primeira ainda existia.
  - **Quarta execução, 13 de 13**, com o `t_mode` e o `a_mode` `0` aplicados sem reinício (`applied` `alarm_tel` e `telemetry`):
    - a telemetria da placa chegou ao banco: 40 leituras em 8 canais;
    - o `X-SIMUT-Cfg` equalizou o banco com a placa: CRC `9265C971`, 5 sensores ativos e 3 contas;
    - o `PUT` de limites, com o token, mudou a placa (`applied: ["alarms"]`), e os limites voltaram ao banco;
    - a 2ª linha entregou `maint_on` e `maint_off` para a janela aberta e fechada pela API, e nenhum `alarm_lim` pela mudança de limite feita pela API;
    - o undeploy não deixou thread do SDK nem class loader (4 threads e 1 loader antes; nenhum depois), e os logs do Tomcat não têm linha `SEVERE`.
- **HTTPS (`SimutBenchHttpsTest`):**
  - par EC P-256 autoassinado com SAN `IP:192.168.3.33`, instalado com `tools/install_tls_cert.py` do [`simut`](https://github.com/angeloINTJ/simut);
  - a placa voltou servindo TLS 24,2 s depois do início da instalação, e o HTTP simples deixou de responder;
  - passos 0 a 7 aprovados; no 7, a conexão ociosa fechou aos 5.043 ms, 4 de 20 POSTs puros falharam, e 20 de 20 pelo SDK responderam, com 6 reenvios.
- **Senha atual de 64 caracteres por HTTPS:** `changePassword("server", sha256Latin1Hex(senhaAtual), senhaNova)` trocou a senha, e o cliente entrou com a nova.
- **`SimutBenchNtpTest`, por HTTPS:** com o DNS apontado para `192.0.2.1` e `192.0.2.2` por `commit_all` (`reboot_for` `net` e `web`), a placa caiu 6,5 s depois do commit, voltou em HTTPS aos 52,1 s e disse `ntp 0` em quatro leituras, até 83 s de `uptime`; `renameSensorsLive` saiu em 14 ms como `SimutApiException(503)`, sem `Retry-After`.
- **Restauração:**
  - a carga da cópia levou 54,4 s, e a releitura saiu idêntica byte a byte (`sha256sum` e `cmp`);
  - a placa voltou em HTTP em 20,8 s, como `simuttft`, e se anunciou de novo como `ver=3.1.0-pro`, a build que o mantenedor tinha deixado;
  - a restauração desfez as senhas da bancada, o certificado, o DNS falso e o destino da telemetria.
- **Segredos:** as quatro senhas da sessão (a temporária do admin, a nova do admin e as duas da `server`) ficaram em arquivos `0600` e chegaram aos testes por variável de ambiente. A varredura de 3.286 arquivos da sessão, com os logs do Tomcat e `java/target`, não achou nenhuma delas; o controle positivo achou a plantada. As cópias da flash, as senhas e o par TLS foram apagados depois da restauração.

## Compatibilidade com a v3.1.1-pro (2026-12-13, host e simulador)

O simut-pro v3.1.1-pro saiu em 2026-12-13. O ramo `compat/simut-pro-3.1.1` faz o SDK suportá-la, e a [bancada na Pico 2 W](#medições-na-bancada-física-2026-12-13-pico-2-w-v311-pro) roda acima.

- **A API:** comparada no código-fonte do firmware em 2026-12-13, a v3.1.1-pro não muda nenhum arquivo de web nem de API em relação à v3.1.0-pro. Nenhuma rota, campo ou resposta muda, e o SDK em Java não compara versões: ele reage ao que o aparelho responde.
- **Simulador:** `--firmware 3.1.1-pro` é o padrão novo e se comporta como a v3.1.0-pro, porque todo comportamento da versão é decidido por ordem de versão (`_since`), nunca por nome. Os testes de versão da v3.1.0-pro rodam de novo numa subclasse contra a v3.1.1-pro: 22 testes, todos aprovados; sem a v3.1.1-pro na lista de versões, 9 deles falham.
- **Suíte de integração Java:** ela escolhia o caminho da v3.0.4-pro para todo firmware que não se chamasse `3.1.0-pro`. Contra o simulador na v3.1.1-pro, a suíte antiga parou em `3.1.1-pro has no server account`. Agora ela compara versões (pelo menos 3.1.0) e passou nas três, e o `build_and_test.sh` roda a v3.1.1-pro com o `SIMU000000000001`, a v3.1.0-pro com o `SIMU000000000003` e a v3.0.4-pro com o `SIMU000000000002`.
- **As listas de versões:** `tools/test_firmware_lists.py` confere que o `build_and_test.sh`, o `--firmware` do `run_e2e.py` e o Docker Compose seguem a lista do simulador. Cada uma de quatro mutações (uma rodada a menos, um UID repetido, uma opção a menos e o Compose sem a versão mais nova) dá exatamente um achado, e o `build_and_test.sh` da `main`, com duas rodadas, dá a versão que faltava.
- **Revisão de contexto limpo:** COM RESSALVAS, sem defeito bloqueante. Dela saíram a frase "não muda nada que um servidor veja", trocada por "nenhuma rota, campo ou resposta da API" (a v3.1.1-pro muda a estabilidade da Pico 2 W, que um servidor percebe), três linhas de Javadoc que diziam "na v3.1.0-pro" onde valia "da v3.1.0-pro em diante" e o teste das listas.
- **Portões:** 11/11 no `02c45bf`, no `f48e5e0`, no `0001d62`, no `01c72f3` e no `e042e95`, cada um numa cópia limpa, de 288 s a 312 s. No `25f5a70`, o portão 9 falhou uma vez no `s16` (o stop depois do reinício pelo link simbólico saiu com 1), com o ruff e o mypy rodando ao mesmo tempo na máquina; repetido sozinho no mesmo commit, o portão do laboratório passou 3 de 3.
- **`run_e2e.py` com o padrão novo do simulador (v3.1.1-pro):** 155 de 155 checagens, com o PostgreSQL 16.16 e 18.7, em 141 s; a equalização viu as 3 contas da v3.1.1-pro.

## Atestações das releases (2026-12-12, host)

A verificação criptográfica que faltava nas publicações da [0.1.0](#publicação-da-010-2026-12-10) e da [0.2.0](#publicação-da-020-2026-12-12). O `gh` do sistema (2.46.0, do Ubuntu) não tem o comando `attestation`, que existe a partir do 2.49.0. Por isso rodou o `gh` 2.107.0, da release oficial, conferido pelo `checksums.txt` dela e instalado numa pasta à parte; ele rodou com uma configuração vazia e o token do `gh` do sistema.

- **Os seis JARs:** baixados das duas releases do GitHub e conferidos pelo `SHA256SUMS` de cada uma. O `gh attestation verify <jar> --repo angeloINTJ/simut-sdk --signer-workflow angeloINTJ/simut-sdk/.github/workflows/release.yml` aprovou os seis, cada um com uma atestação de procedência SLSA (`https://slsa.dev/provenance/v1`). Em cada uma:
  - o SHA-256 do assunto é o do arquivo;
  - a referência é a tag da versão, e o commit é o da tag (`7d5f2be` na 0.1.0, `1ff9641` na 0.2.0);
  - quem assinou foi o `release.yml` deste repositório, nessa tag.

  No terminal, o comando termina em `Verification succeeded!`.
- **No Maven Central:** os seis JARs de lá são os mesmos bytes dos do GitHub, então as mesmas atestações valem para eles.
- **Controles negativos, cada um recusado:**
  - a cópia do JAR da 0.2.0 com um bit trocado: a API não tem atestação para esse SHA-256 (`404`);
  - o JAR certo com `--repo angeloINTJ/simut` (`404`);
  - o JAR certo com o `ci.yml` no `--signer-workflow`: a atestação existe, mas não passa na política;
  - o pacote da atestação, baixado com `gh attestation download`: ele verifica sozinho com `--bundle`, mas não com um bit trocado na assinatura, de 71 bytes.
- **O que mudou na documentação:**
  - **O que o `--repo` sozinho aceita:** a regra que o `gh` aplica ao assinante é `(?i)^https://github\.com/angeloINTJ/simut-sdk/`, ou seja, qualquer workflow deste repositório. Por isso o [`SECURITY.md`](../SECURITY.md#conferir-o-que-você-baixou) e o texto das próximas releases (`tools/release_notes.py`) passaram a pedir também o `--signer-workflow` e a dizer a versão mínima do `gh`.
  - **As releases já publicadas:** depois do CI verde no ramo, a pedido do mantenedor, o `gh release edit` trocou o texto da 0.1.0 e o da 0.2.0 no GitHub pelo que o gerador corrigido produz, e em cada um só a linha do comando mudou. Lido de volta, cada texto bate com o gerado; as tags, os 7 arquivos de cada release e a marca de última release não mudaram.

## Suíte de integração com outro UID (2026-12-12, host e simulador)

A correção do [achado da `simut-2`](#publicação-da-020-2026-12-12), depois da publicação da 0.2.0, no commit `e99a60b`. Rodou só no simulador, com o JDK 21.0.13.1.

- **O que mudou:** a suíte lê o UID no `serial` do `/api/login_init`, o valor que o SDK confere no login de um aparelho registrado, e o usa nos quatro pontos que supunham o `SIMU000000000001`: a leitura de status depois da senha fraca recusada no cliente, a do administrador depois do reinício e os dois testes do registro. As mensagens dão o UID esperado e o recebido. O `build_and_test.sh` roda cada versão com o UID do aparelho dela no Docker Compose: a v3.1.0-pro com o `SIMU000000000001`, e a v3.0.4-pro com o `SIMU000000000002`.
- **Antes:** contra o simulador na v3.0.4-pro com o `SIMU000000000002`, a suíte parou em `Device must not be locked out after client-side rejection`; com o `SIMU000000000001`, passou.
- **Depois:** passou nas quatro combinações, a v3.1.0-pro e a v3.0.4-pro com cada um dos dois UIDs.
- **Mutantes:** devolver o UID fixo a um ponto de cada vez reprovou a suíte contra o `SIMU000000000002` nos quatro: nos dois de status, pela conferência do UID; nos dois do registro, pela recusa do próprio SDK (`says it is SIMU000000000002, not SIMU000000000001: no password was sent to it`).
- **O portão morde:** numa cópia limpa da `main`, o `build_and_test.sh` novo com a suíte antiga passou a v3.1.0-pro e reprovou a v3.0.4-pro, com a mesma mensagem de bloqueio. Com a suíte nova, passou as duas, em 78 s.
- **Portões:** 11/11 no `e99a60b`, numa cópia limpa (`git worktree`), em 289 s. A integração do portão 5 rodou a v3.1.0-pro com o `SIMU000000000001` e a v3.0.4-pro com o `SIMU000000000002`.

## Restauração da Pico 2 W (2026-12-12, noite)

A Pico 2 W da [bancada interrompida](#medições-na-bancada-física-2026-12-12-pico-2-w-v310-pro-interrompida) voltou à USB depois que o mantenedor reiniciou o PC, ainda na v3.1.0-pro e com as senhas da bancada, e ele pediu a restauração.

- **Antes, sem nenhum pedido da bancada:** a placa enumerou na USB às 23:24:16Z. Segundo o log do kernel, 54 s depois a USB dela caiu e voltou em 1 s; depois de mais 6 min 25 s no ar, caiu e voltou de novo. A causa das duas quedas não foi capturada, porque o console estava fechado nas duas. Entre elas, 180 s de leitura passiva do console não trouxeram nenhuma linha.
- **Restauração:** a cópia de 4.194.304 B feita antes da bancada (SHA-256 `30968bddd92d283ee53f343df9ba9947a4376a43ff1a41194a7573084c6c5ca6`, conferido de novo no disco antes da carga) foi gravada com `picotool load --ignore-partitions -v <cópia> -t bin -o 0x10000000 --ser 6A73539D612923CA`, em 54,1 s. A releitura (`picotool save -a`) saiu idêntica byte a byte, pelo `sha256sum` e pelo `cmp`. A placa voltou no HTTP em 18,3 s e se apresentou no `/api/login_init` como `simuttft`, com o serial `6A73539D612923CA` e sem bloqueio. A outra Pico da bancada não foi tocada: todo comando do `picotool` levou `--ser`, e o número USB dela não mudou.
- **O que a placa tem agora:** a flash de antes da bancada, com o firmware, os dados e as senhas dela. A cópia traz o texto de versão `3.1.0-pro` na partição A e `3.0.4-pro` na B. Pelo mDNS (`_simut._tcp`), sem login, a placa restaurada se anuncia como `ver=3.1.0-pro` e `env=releasetwo`: com a flash de antes da bancada, ela roda a imagem da partição A.
- **Depois da restauração, também sem pedidos:** a placa seguiu reiniciando. Nos 29 min seguintes, a USB dela caiu e voltou 11 vezes, a intervalos de 45 s a 4 min 54 s; sete dessas quedas vieram nos 20 min em que nada desta sessão falou com a placa. Numa janela de 6 min, com o console aberto e um ping a cada 2 s como único pedido, houve uma queda: a placa deixou de responder ao ping 15 s antes dela, e o console mostrou o watchdog com a mesma assinatura da tag:
  `System boot: HW WATCHDOG: Core 0 loop stalled (no feed in WDT window). C0=[HIST_SAMPLE] C1=[DISPLAY] at up=277213ms`
  O ping voltou 15 s depois da queda.
- **O que isso responde:** a [pergunta da bancada interrompida](#medições-na-bancada-física-2026-12-12-pico-2-w-v310-pro-interrompida), se o firmware anterior da placa fazia o mesmo. Com a flash de antes da bancada, a placa roda uma `3.1.0-pro`, e essa imagem também reinicia pelo watchdog, com a mesma assinatura, mesmo sem pedidos.
- **Segredos:** a cópia da flash, a releitura e as duas senhas da bancada foram apagadas depois da conferência, e nenhuma senha passou pela saída da sessão. As capturas do console ficaram com o mantenedor, fora do repositório.

## Publicação da 0.2.0 (2026-12-12)

Do commit da release ao Maven Central, com o commit `1ff9641` e a tag `v0.2.0`. As conferências do lado de quem baixa rodaram nesta máquina (Temurin 21.0.13.1+2, Maven 3.9.16), com os arquivos baixados do GitHub e do Central.

- **Portões antes do push:** 11/11 no `1ff9641`, na árvore de trabalho e numa cópia limpa (`git worktree`), em 287 s cada.
- **CI no GitHub:** o push do ramo `compat/simut-pro-3.1.0` (execução `49027947637`) e o da `main`, de `04e6f78` a `1ff9641` (9 commits, avanço direto do ramo; execução `49028714130`), passaram nos 11 portões, nenhum pulado, em 6 min 47 s e 5 min 29 s.
- **Tag e workflow de release:** a tag anotada `v0.2.0` (objeto `53a9ffd`, no `1ff9641`) disparou o `release.yml` (execução `49029341067`), que levou 6 min 9 s com o Temurin 21.0.13 e o Python 3.14.10. Ele conferiu a tag contra o `pom.xml` e passou nos 11 portões em 5 min 31 s. O `mvn -Prelease deploy`, em 13 s com o envio e a espera da validação, mandou ao Portal os três JARs, o pom e as quatro assinaturas (implantação `ca364d83-5d30-4c64-b8be-838ab1a0e02c`), e o Portal os validou às 21:42:44Z. A release no GitHub saiu às 21:42:51Z, com 7 arquivos.
- **Release no GitHub, conferida como quem baixa:** com os comandos do [`SECURITY.md`](../SECURITY.md#conferir-o-que-você-baixou), o `sha256sum --check` deu `OK` nos três JARs, e o `gpg --verify`, num chaveiro vazio só com a chave baixada do `keyserver.ubuntu.com`, deu `GOODSIG` nas três assinaturas, com a impressão digital `7B15…64BA`. A API de atestações devolve uma atestação para o SHA-256 de cada JAR.
- **Build reproduzível entre máquinas:** a tag montada aqui numa cópia limpa, com o `javac` 21.0.13.1, deu o JAR (`079693c39b691f19…`) e as fontes (`5d22e90953f52b8e…`) iguais byte a byte aos do CI. O Javadoc diferiu (`66bb8fb082a74cbd…` no CI, `e327b0c40af8d7c5…` aqui) em 1 de 85 arquivos, o `index-all.html`, em 7 linhas. É a mesma diferença da 0.1.0: no CI, os links para métodos levam o nome da classe na frente.
- **O tamanho do JAR:** o da release tem 68.937 B, e o que o `build_and_test.sh` monta, 58.643 B. O da release tem as mesmas 33 entradas e mais 5 do Maven (`META-INF/maven/…`, com o pom), e as classes dele levam as informações de depuração completas: 60.438 B comprimidas, contra 52.451 B.
- **Maven Central:** o mantenedor apertou **Publish** antes das 21:50:19Z, quando o JAR ainda dava `404`. O `repo1.maven.org` passou a servi-lo às 21:53:56Z, numa consulta de minuto em minuto. Os 24 arquivos da versão (o JAR, as fontes, o Javadoc e o pom, cada um com o `.asc` e as somas `sha1`, `md5`, `sha256` e `sha512`) conferem: os JARs são os mesmos bytes da release do GitHub, o pom é o `java/pom.xml` da tag, as quatro somas de cada arquivo batem, e o `gpg --verify` com a chave do servidor deu `GOODSIG` nos quatro. O `maven-metadata.xml` dá `0.2.0` como `latest` e `release`, e lista a `0.1.0` e a `0.2.0`.
- **Do lado de quem usa:** um projeto novo, só com o trecho de dependência do README e um repositório local vazio, baixou o `simut-sdk-0.2.0.jar` do Central (o `_remote.repositories` diz `central`, e os bytes são os conferidos acima). Ele compilou com `--release 17` e rodou, com o JDK 21.0.13.1, uma classe que carrega o `SimutClient` desse JAR e acha o `setUserPermissions(int, int)`.
- **Imagem Docker do simulador, refeita:** com Docker 29.1.3 e Compose 2.40.3, `docker compose up --build` subiu a `simut-1` na v3.1.0-pro e a `simut-2` na v3.0.4-pro, como diz o `GET /_sim/state` de cada uma. Os processos rodam com o uid 10001, as portas escutam só em `127.0.0.1:18081` e `127.0.0.1:18082`, e a conexão pelo IP da rede foi recusada. O `tools/bench_openapi_parity.py` conferiu 11 de 11 respostas com o contrato em cada uma (a sonda do `503` de `/api/calib` foi pulada: ela só roda com `ntp 0`). A suíte de integração Java passou contra a `simut-1`. Contêineres e imagens removidos ao fim.
- **Achado: a suíte de integração Java espera o UID padrão do simulador.** Contra a `simut-2` (`SIMU000000000002`), ela parou no teste de usuários com `Device must not be locked out after client-side rejection`. A conferência compara o UID com `SIMU000000000001`, e a mensagem fala de bloqueio onde a diferença é o UID. Num contêiner avulso da mesma imagem, na v3.0.4-pro e com o UID padrão, a suíte passou; avisada de que ele rodava a v3.1.0-pro, ela parou na conferência da versão (`The simulator must run as 3.1.0-pro, got 3.0.4-pro`). Corrigido depois da publicação ([detalhes](#suíte-de-integração-com-outro-uid-2026-12-12-host-e-simulador)).
- **Correção:** a conferência da versão não é o primeiro teste da suíte, ao contrário do que diziam o CHANGELOG da 0.2.0, o comentário do `build_and_test.sh` e a [seção da compatibilidade](#compatibilidade-com-a-v310-pro-2026-12-12-host-e-simulador). Ela vem depois de dois testes que não mudam com a versão (o JSON em UTF-8 e os usuários), que passaram nas duas, e antes de todo teste que muda. O achado acima mostra o efeito: uma falha num desses dois aparece antes da conferência. O CHANGELOG e o comentário foram corrigidos.
- **O texto da release no GitHub:** gerado na tag, ele manteve a frase antiga até a noite de 2026-12-12. Então, a pedido do mantenedor, o `gh release edit` o trocou pelo que o `tools/release_notes.py 0.2.0` gera do CHANGELOG corrigido, e só essa frase mudou. Lido de volta, o texto bate com o gerado; a tag, os 7 arquivos e a marca de última release não mudaram.

## Compatibilidade com a v3.1.0-pro (2026-12-12, host e simulador)

O ramo `compat/simut-pro-3.1.0` acompanha o simut-pro v3.1.0-pro, de 2026-12-12, sem deixar a v3.0.4-pro. Tudo abaixo rodou no host e no simulador; a placa está na [seção seguinte](#medições-na-bancada-física-2026-12-12-pico-w-v310-pro).

- **A API das duas versões, comparada no código-fonte do firmware.** Do código, foram lidos o `commit_all` (seções `users` e `sys`), o `GET /api/config`, o `login_chpass`, a telemetria e a leitura do log de eventos. Dos documentos, a integração com o servidor, a API e a autorização. O que muda para um servidor:
  - **A conta fixa `server`:**
    - nasce com `7433`, senha aleatória, troca obrigatória e sem PIN;
    - uma conta `server` feita à mão é adotada e perde o PIN;
    - o aparelho recusa `del` e `pin` sobre ela a qualquer conta;
    - `reset` só vale para um administrador ou para ela mesma;
    - `add` com esse nome é recusado.
  - **A ação `perm`**, com a regra de quem muda quem.
  - **O `log_n`**, de 2 a 64, em `GET /api/config` e em `commit_all`. Fica num byte que só a gravação escreve: até a primeira gravação ele é 0, lido como 6, então gravar 6 num aparelho novo reinicia a placa uma vez. O simulador guardava 6 desde o início e só passou a reproduzir esse byte depois que a releitura do código-fonte achou a diferença.
  - **O `t_port`:** 0 ou vazio passa a valer a porta padrão do transporte.
  - **A senha atual de 64 bytes** do `login_chpass` por HTTPS passa a ser lida como o resumo.
- **O que não muda:** o corpo e os cabeçalhos do webhook, o formato de `/api/logs` e as demais rotas que o SDK usa. O teto de 16 ações por pedido `users` já valia na v3.0.4-pro.
- **SDK:**
  - `setUserPermissions`;
  - a recusa de senha nova com 64 caracteres ou 64 bytes em UTF-8;
  - o Javadoc das recusas da conta `server`.
  - **Testes:**
    - 3 casos novos de comportamento contra o aparelho falso e 1 caso novo no teste unitário de senha;
    - 10 mutantes do SDK, cada um pego por um teste:
      - sem a regra dos 64 caracteres, sem a dos 64 bytes e sem as duas;
      - sem a explicação do `users.type` ou com a frase ambígua da primeira versão;
      - com o tipo da ação errado e com a recusa ignorada;
      - com `_dry`, `_nosave` ou `_reboot` no commit.
- **Simulador:**
  - `--firmware`, com a v3.1.0-pro como padrão;
  - a suíte foi de 66 para 77 testes;
  - 31 mutantes das regras novas, cada um pego por um teste. Um mutante equivalente, uma condição que dava o mesmo resultado na v3.0.4-pro, foi trocado por um que muda o comportamento.
- **Contrato:**
  - 63 amostras positivas e 96 negativas, antes 49 e 77;
  - 53 regras, antes 50;
  - 367 mutantes, cada um pego pela regra certa (antes 330), e 23 controles.
  - As amostras da v3.1.0-pro foram escritas a partir do código-fonte do firmware, sem captura numa placa.
- **Integração Java:**
  - o `build_and_test.sh` roda a suíte contra o simulador nas duas versões;
  - a suíte confere primeiro que o simulador diz a versão esperada: com o simulador na v3.0.4-pro e a suíte esperando a v3.1.0-pro, ela reprova nessa checagem (`The simulator must run as 3.1.0-pro, got 3.0.4-pro`);
  - na v3.1.0-pro, o teste novo percorre o provisionamento do MANUAL §2 pelo SDK:
    1. as recusas que protegem a `server`;
    2. o administrador dá `CALIB` e faz o reset;
    3. a `server` entra com a senha de uso único e conclui a troca;
    4. a `server` muda os bits de uma conta, que mantém a senha, a troca pendente e o PIN.

- **Revisão de contexto limpo, em duas partes (2026-12-12):** uma do simulador e do contrato, outra do SDK e da documentação. As duas voltaram com ressalvas e sem nada bloqueante. Corrigido depois:
  - **Frase da exceção:** a de `setUserPermissions` dava para ler ao contrário.
  - **Teste que não mordia:** o do `perm` não via `_dry`, `_nosave` nem `_reboot` no commit (o mutante sobrevivia).
  - **Regras sem teste:**
    - o administrador por bits fora da posição 0;
    - o bit que a conta já tinha e quem chama não tem;
    - a sessão que termina quando a conta reseta a própria senha.
  - **Textos que generalizavam:**
    - "toda rota responde `409`", quando há rotas isentas;
    - "a seção `sys` só aplica", quando a v3.1.0-pro também aplica `log_n`;
    - "só põe os bits que tem", quando manter um bit que a conta já tinha vale.
  - **Simulador:** um `SIMUT_FIRMWARE` inválido saía como erro sem tratamento.
  - **Datas e contagens:** saíram as que só o repositório fechado confere.

## Medições na bancada física (2026-12-12, Pico W, v3.1.0-pro)

- **Placa:** a Pico W da bancada (`E6642815E34C1824`, nome `SIM0025`), em `192.168.3.24:8080`. A outra Pico da bancada não foi tocada: todo comando do `picotool` levou `--ser`, e ela ficou na mesma porta a sessão inteira.
- **Imagem:**
  - a `pico_w_release` da tag `v3.1.0-pro`, compilada num clone separado do firmware;
  - o `.bin` tem 1.038.876 B, o tamanho que as notas do firmware registram para essa imagem, e a imagem se apresenta como `v=3.1.0-pro` e `env=release`.
- **Código do SDK:** o do ramo, com o passo 2b novo do `SimutBenchVerificationTest`. Antes da placa, `bash java/build_and_test.sh` passou as suítes do host, com a integração contra o simulador nas duas versões.
- **Cópia, gravação e migração:**
  - duas leituras da flash (2.097.152 B) idênticas, SHA-256 `7112c2a708c9a87412f4daaeb35ad17c6e2a3811c803a3b16eb5f3cc15628113`;
  - a imagem foi gravada pela USB em 14,9 s, o que mantém o sistema de arquivos, e a placa voltou em HTTP em 29,3 s;
  - a primeira partida pôs a `server` na posição 4, a primeira livre, e as demais contas ficaram;
  - `GET /api/config` trouxe `log_n` 6, que nunca tinha sido gravado, e o `t_port` 8443 que a v3.0.4-pro guardava.
- **`SimutBenchVerificationTest`:** passos 1 a 6b aprovados, com o CRC de configuração `6709CFDD` no início.
  - **Passo 1, o provisionamento do MANUAL §2 feito pelo SDK:**
    1. o admin achou a `server` em `listUsers()`;
    2. deu a ela `CALIB` com `setUserPermissions`, ficando com 7945;
    3. fez o reset da senha;
    4. a `server` entrou com a senha de uso único e concluiu a troca obrigatória.
  - **Passo 2b, novo:**
    - o `setUserPermissions` da `server` mudou os bits de uma conta e manteve o PIN dela;
    - a placa recusou o bit que a `server` não tem (`users.perms`);
    - recusou com `users.id` o `perm` no admin, o `perm` nela mesma, a exclusão dela e o PIN para ela;
    - recusou com `users.name` uma conta nova `SERVER`.
- **`SimutBenchReviewTest`:** passos 1 a 4, 5a e 6 aprovados; o 5b não foi exercitado, como nas bancadas da v3.0.4-pro.
  - No passo 4, a chamada depois do ensaio com `reboot:true` levou 33 ms, contra 896 ms de uma chamada com login.
  - No passo 5a, a placa fechou a conexão ociosa aos 4.996 ms; 6 de 20 POSTs puros falharam, e 20 de 20 pelo SDK responderam, com 5 reenvios.
- **`SimutBenchAlarmLimitTest`:** 9 de 9 no slot 0, que voltou ao que era (alarme desligado, manutenção 0 s, `temp` de 0,9 a 1,0).
- **`SimutBenchTouchTest`, por HTTP:**
  - o toque fez o ensaio responder `503` com `Retry-After: 5` em 46 ms, e `200` de novo 5.099 ms depois;
  - com 3 retentativas, o SDK recebeu `[503, 200]` em 5.054 ms;
  - sem retentativas, desistiu em 24 ms com `SimutBusyException(retryAfter=5)`;
  - com um toque a cada 3 s, desistiu aos 10.062 ms.
- **Paridade OpenAPI (`tools/bench_openapi_parity.py`), com o contrato novo:**
  - por HTTP com o relógio acertado, 11 de 11, inclusive `GET /api/users` com a `server` e `GET /api/config` com `log_n`;
  - por HTTPS com `ntp 0`, 12 de 12, com o `503` de `/api/calib`.
- **O que só a v3.1.0-pro faz, conferido na placa com ensaios (`_dry=1`):**
  - **`log_n`:** com o valor nunca gravado, `log_n` 6 respondeu `reboot: true` e `reboot_for: ["web"]`. O commit real reiniciou a placa: na leitura seguinte, o `uptime` era de 40 s. Depois disso, o ensaio do mesmo 6 respondeu `reboot: false`, e `log_n` 1 foi para `rejected`.
  - **`t_port`:** 0 e `""` foram aceitos (`applied: ["telemetry"]`), e -1 e 65536 foram para `rejected`.
- **HTTPS (`SimutBenchHttpsTest`):**
  - par EC P-256 autoassinado com SAN `IP:192.168.3.24`, só no scratchpad da sessão, instalado com `tools/install_tls_cert.py` do [`simut`](https://github.com/angeloINTJ/simut);
  - a placa voltou servindo TLS em 24,0 s, e o HTTP simples deixou de responder;
  - passos 0 a 7 aprovados.
- **Senha atual de 64 caracteres por HTTPS:**
  - `changePassword("server", sha256Latin1Hex(senhaAtual), senhaNova)` trocou a senha, e o cliente entrou com a nova;
  - um firmware que passasse esse campo pelo hash de novo compararia SHA-256(SHA-256(senha)) com o guardado e recusaria;
  - é o caminho que o Javadoc de `changePassword` indica.
- **`SimutBenchNtpTest`, por HTTPS:**
  - com o DNS apontado para `192.0.2.1` e `192.0.2.2` por `commit_all` (`reboot_for` `net` e `web`), a placa voltou em 51,9 s e disse `ntp 0` em três leituras, até 80 s de `uptime`;
  - `renameSensorsLive` saiu em 41 ms como `SimutApiException(503)`, sem `Retry-After`.
- **Restauração:**
  - a carga da cópia levou 31,1 s, e a releitura saiu idêntica byte a byte;
  - a placa voltou em HTTP em 27,4 s, como `SIM0025`, na v3.0.4-pro;
  - a restauração desfez as senhas da bancada, o certificado, o DNS falso e o `log_n` gravado.
- **Segredos:** as quatro senhas da sessão (a temporária do admin, a nova do admin e as duas da `server`) ficaram em arquivos `0600` e chegaram aos testes por variável de ambiente. A varredura dos 19 arquivos da sessão e dos 154 de `java/target` não achou nenhuma delas; o controle positivo achou a que foi plantada.
- **Exemplo Tomcat 11 + PostgreSQL contra a placa:** veio numa segunda gravação da v3.1.0-pro, no mesmo dia, pedida depois da primeira bancada.
  - **Imagem:** a mesma, compilada de novo da tag, saiu com o mesmo SHA-256 da primeira (`9f291e5c…`).
  - **Cópia da flash:** feita antes, com duas leituras idênticas, SHA-256 `dd2b048171df1d5da4e1cbbc480f127488b831ab15bb0942f503180f4c500f3f`. Difere da primeira porque a placa gravou histórico e log entre as duas bancadas. Ela voltou em 24,7 s.
  - **Provisionamento pelo SDK, como no MANUAL §2:**
    - a `server` estava na posição 4, com 7433 e sem PIN, como a primeira partida a cria;
    - o admin concluiu a troca obrigatória dele, deu a `CALIB` à `server` (7945) e fez o reset dela;
    - a `server` entrou com a senha de uso único de 8 caracteres e concluiu a troca.
  - **Primeira execução, reprovada pelo README do exemplo:**
    - a configuração da placa trazia a telemetria com TLS (`t_sec` `true`), e o passo 7 não o desligava;
    - a placa abriu TLS com o Tomcat, que fala HTTP simples, e o log dele mostrou `Invalid character found in method name [0x160x030x01...]`, com `400` às cinco tentativas;
    - o passo 7 agora manda `"t_transport":0,"t_sec":false` com o destino, e diz o que conferir.
    - Desligar o TLS reiniciou a placa uma vez (`reboot_for` `["mqtt"]`, a classe que o firmware dá à troca de transporte e de TLS).
  - **Segunda execução:** parou no login logo depois desse reinício, por causa do arnês. Ele chamava o `login_init` antes de a placa cair, e o nonce, emitido pela partida antiga, não valia na nova. O arnês agora espera a queda e a volta.
  - **Terceira execução, 13 de 13**, com o Tomcat 11.0.30 e o JDK 21.0.13.1 no endereço da rede local, o PostgreSQL 18.7 e a conta de serviço `server`:
    - o destino novo entrou sem reinício (`applied` `telemetry`), e `/api/config` mostrou `t_transport` 0 e `t_sec` `false`;
    - a telemetria da placa chegou ao banco: 8 leituras em 8 canais, num `POST` vindo de `192.168.3.24`;
    - o `X-SIMUT-Cfg` equalizou o banco com a placa: CRC `FB01EBE4`, 5 sensores ativos e 6 contas, a `server` entre elas;
    - o `PUT` de limites, com o token, mudou a placa (`temp` de 0,9 a 1,0 para −0,1 a 2,0, `applied: ["alarms"]`), e os limites voltaram ao banco pelo webhook;
    - a 2ª linha entregou `maint_on` e `maint_off` para a janela aberta e fechada pela API, e nenhum `alarm_lim` pela mudança de limite feita pela API;
    - o undeploy não deixou thread do SDK nem class loader (4 threads e 1 loader antes; nenhum depois), e os logs do Tomcat não têm linha `SEVERE`.
  - **Restauração:** a carga levou 31,2 s, e a releitura saiu idêntica byte a byte; a placa voltou em 23,7 s, como `SIM0025`.
  - **Segredos:** a varredura dos 42 arquivos da rodada, com os logs do Tomcat, e do log do `run_e2e.py` não achou nenhuma das três senhas; o controle positivo achou a plantada.
- **`run_e2e.py` com o simulador na v3.1.0-pro:**
  - A primeira rodada deu 153 de 155: a checagem de equalização esperava 2 contas, e a v3.1.0-pro tem também a `server`.
  - O arnês agora espera as contas da versão que o simulador diz reproduzir e ganhou `--firmware`.
  - Depois disso, 155 de 155 na v3.1.0-pro, com o PostgreSQL 16.16 e 18.7, e 78 de 78 na v3.0.4-pro, com o 18.7.
- **O que não rodou:** a bancada completa na Pico 2 W ([a tentativa](#medições-na-bancada-física-2026-12-12-pico-2-w-v310-pro-interrompida)).

## Medições na bancada física (2026-12-12, Pico 2 W, v3.1.0-pro, interrompida)

- **Placa:** a Pico 2 W da bancada (`6A73539D612923CA`, nome `simuttft`), em `192.168.3.33:8080`, trocada pelo mantenedor na mesma tarde e ligada à USB a pedido da bancada. A outra Pico da bancada não foi tocada.
- **Imagem:** a `pico2_w_release` da tag `v3.1.0-pro`, compilada num clone separado do firmware. O `.bin` tem 1.038.300 B, o tamanho que as notas do firmware registram para essa imagem, e a imagem se apresenta como `env=releasetwo`.
- **Cópia e gravação:**
  - duas leituras da flash (4.194.304 B) idênticas, SHA-256 `30968bddd92d283ee53f343df9ba9947a4376a43ff1a41194a7573084c6c5ca6`;
  - a placa tem tabela de partições, com programa nas partições A e B;
  - a imagem foi gravada só na A, com `picotool load -v -x -p 0`, o caminho que o firmware documenta para uma placa que já tem a tabela; a gravação foi verificada;
  - a placa voltou em 21,3 s, e `/api/status` disse `ver` `3.1.0-pro`, `env` `releasetwo` e `slot` `A`.
- **`SimutBenchVerificationTest`:** passos 1 a 6b aprovados, com o CRC de configuração `9BD644F8` no início, o provisionamento da `server` pelo SDK (passo 1) e o passo 2b. A `server` ficou na posição 2.
- **`SimutBenchReviewTest`:** os passos 1 a 4 passaram (no 4, 28 ms depois do ensaio com `reboot:true`, contra 403 ms com login). No passo 5a, a conexão ociosa ficou 30 s sem fechar, e o teste parou. É o que se vê quando a placa reinicia no meio da espera: a conexão morre sem aviso.
- **`SimutBenchAlarmLimitTest`:** não começou: a placa estava fora do ar (conexão recusada em `/api/login_init`).
- **O watchdog do firmware:**
  - **Com pedidos, a cada 5 s:** durante 4 minutos, com um login e uma leitura de `/api/status` a cada 5 s, o `uptime` voltou a zero 2 vezes, e o console mostrou 3 partidas pelo watchdog, todas com a mesma assinatura:
    `System boot: HW WATCHDOG: Core 0 loop stalled (no feed in WDT window). C0=[HIST_SAMPLE] C1=[DISPLAY] … hp=740 (227)`
    As três vieram aos 30.173 ms, 54.971 ms e 71.123 ms de `uptime`.
  - **Sem nenhum pedido:** só lendo o console, a placa ficou 223 s no ar, passando por mais de três amostras do histórico (`h_int` 1 min).
  - **Uso da placa:** o sistema de arquivos estava em 19,6 % (204.800 de 1.044.480 B), longe dos 86 % em que a amostra apaga histórico antigo, e havia 279.980 B livres de memória.
  - **O que é:** um reinício do próprio firmware: o watchdog dele reinicia a placa quando o laço do Core 0 para de alimentá-lo, e o console diz em que tarefa cada núcleo estava. Os pedidos eram comuns (login e `/api/status`) e vieram de um cliente só, e os reinícios foram frequentes o bastante para derrubar as suítes.
  - **O que não se sabe:** se o firmware anterior da placa fazia o mesmo. A comparação ficou por fazer, porque a USB caiu. Respondido na mesma noite, depois da restauração ([detalhes](#restauração-da-pico-2-w-2026-12-12-noite)).
- **Decisão:** o mantenedor decidiu publicar a 0.2.0 sem a bancada na Pico 2 W (2026-12-12). O SDK não pode evitar esse reinício. O que ele faz diante dele está no CHANGELOG da 0.2.0, em "Conhecido".
- **Estado em que a placa ficou:**
  - a USB caiu antes da restauração, e a placa continuou rodando a v3.1.0-pro na partição A, com as senhas da bancada no `admin` e na `server`;
  - a cópia da flash e essas duas senhas ficaram com o mantenedor, fora do repositório, junto com os comandos para restaurar a placa;
  - a releitura da cópia guardada saiu com o mesmo SHA-256 da original;
  - na mesma noite, com a USB de volta, a placa foi restaurada ([detalhes](#restauração-da-pico-2-w-2026-12-12-noite)).
- **Segredos:** as senhas ficaram em arquivos `0600` e chegaram aos testes por variável de ambiente. A varredura dos 14 arquivos da sessão, com a captura do console, não achou nenhuma; o controle positivo achou a plantada.

## Publicação da 0.1.0 (2026-12-10)

Do push da `main` ao Maven Central, com o commit `7d5f2be` e a tag `v0.1.0`. As conferências do lado de quem baixa rodaram nesta máquina (Temurin 21.0.13.1+2, Maven 3.9.16), com os arquivos baixados do GitHub e do Central.

- **CI no GitHub:** o push da `main`, de `3787b8b` a `7d5f2be` (24 commits, avanço direto do ramo `release/0.1.0`), disparou o `ci.yml` (execução `48617661310`), que passou nos 11 portões, nenhum pulado, em 5 min 56 s, contra 4 min 25 s nesta máquina. Os mais lentos lá foram o 9 (91,2 s), o 8 (81,9 s) e o 5 (68,6 s).
- **Proteção da `main`:** ativada pela API depois do CI e lida de volta. A checagem `ci_local` do app `github-actions` (id 15368) é obrigatória, com o ramo atualizado (`strict`); force-push e exclusão estão bloqueados para todos; não há revisão obrigatória; e o administrador ainda envia direto (`enforce_admins` desligado).
- **Tag e workflow de release:** a tag anotada `v0.1.0` (objeto `a245dd9`, no `7d5f2be`) disparou o `release.yml` (execução `48619300196`), que levou 5 min 40 s com o Temurin 21.0.13 e o Python 3.14.10. Ele conferiu a tag contra o `pom.xml` e passou nos 11 portões; o `mvn -Prelease deploy`, em 12,2 s com o envio e a espera da validação, mandou ao Portal o pom, os três JARs e as quatro assinaturas (implantação `60eb0e2d-5ec4-41a5-b4c8-a21694ceae11`), e o Portal os validou. A release no GitHub saiu às 18:47:46Z, com 7 arquivos.
- **Release no GitHub, conferida como quem baixa:** com os comandos do [`SECURITY.md`](../SECURITY.md#conferir-o-que-você-baixou), o `sha256sum --check` deu `OK` nos três JARs, e o `gpg --verify`, num chaveiro vazio só com a chave baixada do `keyserver.ubuntu.com`, deu `GOODSIG` nas três assinaturas, com a impressão digital `7B15…64BA`. A API de atestações devolve uma atestação para o SHA-256 de cada JAR.
- **Build reproduzível entre máquinas:** a tag montada aqui numa cópia limpa deu o JAR (`e96f533de04905cd…`) e as fontes (`7dd998aec4b1eaae…`) iguais byte a byte aos do CI. O Javadoc diferiu (`9d7b78cd58612197…` no CI, `6013c9f80d882cb2…` aqui) em 1 de 85 arquivos, o `index-all.html`, em 6 linhas: no CI os links para métodos levam o nome da classe na frente (`SimutClient.updateAlarms(List)`), aqui não. A causa provável é o JDK (21.0.13 no CI, 21.0.13.1 aqui); não foi confirmada com o mesmo JDK.
- **Maven Central:** o mantenedor apertou **Publish** pouco antes das 18:52:38Z, quando o JAR ainda dava `404`; o `repo1.maven.org` passou a servi-lo às 18:58:18Z. Os 24 arquivos da versão (o JAR, as fontes, o Javadoc e o pom, cada um com o `.asc` e as somas `sha1`, `md5`, `sha256` e `sha512`) conferem: os JARs são os mesmos bytes da release do GitHub, o pom é o `java/pom.xml` da tag, as quatro somas de cada arquivo batem, e o `gpg --verify` com a chave do servidor deu `GOODSIG` nos quatro. O `maven-metadata.xml` dá `0.1.0` como `latest` e `release`.
- **Do lado de quem usa:** um projeto novo, só com o trecho de dependência do README e um repositório local vazio, baixou o `simut-sdk-0.1.0.jar` do Central (o `_remote.repositories` diz `central`), compilou com `--release 17` e rodou, com o JDK 21.0.13.1, uma classe que carrega o `SimutClient` desse JAR.

## Preparação da 0.1.0 (2026-12-10, host)

Tudo nesta seção rodou nesta máquina (Ubuntu 26.04.1, Temurin 21.0.13.1, Maven 3.9.16), sem placa.

- **Build reproduzível pelo Maven:** dois builds de release (`-Prelease -Dgpg.skip=true package`), cada um numa cópia limpa de `java/`, deram o mesmo SHA-256 nos três artefatos: JAR `60b2cffbdb5ca99e…`, fontes `4f21673375fcf573…` e Javadoc `971256620b1a36f8…` (16 primeiros dígitos). Antes, sem `project.build.outputTimestamp`, dois builds do mesmo commit davam JARs diferentes (`94e97948…` e `fd7f65ba…`): o conteúdo era igual e só as datas das entradas mudavam.
- **Build reproduzível pelo script:** o `java/build_and_test.sh` grava as entradas com a data do `pom.xml` (`jar --date`); dois builds deram o mesmo SHA-256 (`f867df11d8f1b4b5…`), com as entradas em 2026-12-10 00:00:00. Os dois caminhos não geram o mesmo JAR entre si (o Maven acrescenta `META-INF/maven/` e o manifesto dele): o artefato publicado é o do Maven.
- **Assinatura:** com uma chave descartável (RSA 3072, gerada e apagada no scratchpad), `mvn -Prelease -DskipUpload=true deploy` assinou o pom e os três JARs pelo signer BouncyCastle, lendo a chave de `MAVEN_GPG_KEY`; o `gpg --verify` deu `Good signature` nos quatro, e um JAR com um byte a mais deu `BAD signature`. O pacote para o Central (`central-bundle.zip`) trouxe o pom, os três JARs, os `.asc` e as somas `md5`, `sha1`, `sha256` e `sha512` de cada um, sem enviar nada. O JAR assinado tem o mesmo SHA-256 do build sem assinatura.
- **Chave de release (2026-12-10):** RSA 4096 só de assinatura, sem subchaves, impressão digital `7B15AC1A4822C9CE9370FA39DA333BAEBAC564BA`, válida até 2028-12-09, com o nome e o e-mail noreply do GitHub, gerada nesta máquina (GnuPG 2.4.8) com uma senha aleatória de 40 caracteres que nunca foi impressa. Uma só exportação da chave privada foi a testada e a gravada no `MAVEN_GPG_KEY`. Com a chave e a senha só pelo ambiente e o agente desligado (`-Dgpg.useagent=false`), como no CI, o `mvn -Prelease -DskipTests clean verify` assinou o pom e os três JARs; num chaveiro vazio, só com a chave baixada do `keyserver.ubuntu.com`, o `gpg --verify` deu `GOODSIG` nos quatro, com a mesma impressão digital. Controles negativos: um JAR com um byte a mais deu `BADSIG`, e a senha errada derrubou o build (`PGPException: checksum mismatch`). O `gpg --send-keys` para o `keyserver.ubuntu.com` terminou sem erro, mas a busca pela chave deu `404`; o reenvio pelo `POST /pks/add` respondeu `inserted`, e a busca passou a dar `200`. O `keys.openpgp.org` devolve a chave (`200`) sem pacote de identidade, como faz até o e-mail ser confirmado.
- **Portão 10 (`tools/check_maven_build.py`):** passou em 13,7 s. Controles negativos numa cópia do repositório: sem `project.build.outputTimestamp`, os três JARs diferiram entre os dois builds (saída 1); com o exemplo chamando um método que o SDK não tem, o exemplo não compilou (saída 1).
- **Workflows (`tools/test_workflows.py`, 8 testes):** confere que toda action está fixada num SHA de commit com a versão em comentário, as permissões, a ordem tag → portões → Central → release e o `autoPublish` desligado. A mutação que troca o SHA do `actions/checkout` por `@v7` deu exatamente uma falha. Os workflows ainda não rodaram no GitHub, e o `actionlint` não rodou: o ambiente desta sessão não permitiu baixar o binário.
- **Contrato:** `name` e `serial` do `login_init` passaram a obrigatórios; as duas amostras negativas novas mordem (tirar `serial` do `required` deu exatamente um achado: `login_init sem serial`), e o teste de prosa novo falha no contrato antigo (2 falhas) e passa no novo.
- **Testes que não mordiam (revisão de testes de 2026-12-10):** cinco mutantes do SDK passavam pelas três suítes: o relogin depois de um `401` desligado no caminho de formulário (M1a) e no caminho JSON (M1b), o relogin sem reenviar o pedido no caminho JSON (M1d), uma espera fixa de 3 s no lugar do `Retry-After` (M2e) e a comparação do CRC conhecido com `equals` em vez de `equalsIgnoreCase` (M3d). A suíte de comportamento ganhou cinco testes (45 no total) com o aparelho falso respondendo `401`, `503` com `Retry-After: 1` e um CRC que só difere em maiúsculas; cada mutante agora reprova num deles, e seis mutantes a mais (segundo relogin, espera fixa de 5 s, nenhuma espera, relogin sem reenvio no formulário) também. Um mutante ainda sobrevive: a mesma troca para `equals` na comparação do CRC da coleta de seguimento. `bash java/build_and_test.sh` passou com os testes novos em 38 s.
- **Imagem Docker do simulador, refeita:** com Docker 29.1.3 e Compose 2.40.3+ds1-0ubuntu1, `docker compose up --build` subiu os dois aparelhos; os processos rodam com o uid 10001, as portas escutam só em `127.0.0.1:18081` e `127.0.0.1:18082`, e a conexão pelo IP da rede (`192.168.3.31`) foi recusada. O `login_init` do contêiner trouxe `name` e `serial`, e `tools/bench_openapi_parity.py` conferiu 11 de 11 respostas com o contrato novo (a sonda do `503` de `/api/calib` foi pulada: ela só roda com `ntp 0`). Contêineres e imagem removidos ao fim.
- **Respostas com prazo e tamanho (revisão de segurança de 2026-12-10):** a revisão reproduziu, com um aparelho falso, três falhas do SDK: um corpo que para no meio prendia a chamada para sempre (viva depois de 15 s com `requestTimeout` de 2 s), e com ela a fila do aparelho e o `close()`; um corpo sem fim ou um `Content-Length` de 4 GB esgotavam a memória (`OutOfMemoryError` na thread seletora do `HttpClient` com `-Xmx256m`); e as mensagens das exceções levavam o corpo do aparelho inteiro, com CR/LF e sequências ANSI. Agora toda troca passa por `SimutClient.boundedSend`, com o `requestTimeout` valendo para a resposta inteira e teto de 256 KiB, e as mensagens levam no máximo 200 caracteres limpos. A suíte nova `SimutTransportLimitsTest` (5 casos, no `build_and_test.sh`) passa no código novo, inclusive com `-Xmx64m` (2,8 s), e falha nos 5 casos contra o JAR anterior (SHA-256 `26b943e5b8dad1ec…`): o primeiro chamador da resposta parada não voltou a tempo, o corpo sem fim e o `Content-Length` enorme passaram do vigia de 20 s, o teto não existia, e a mensagem guardava 8.800 caracteres do corpo. `bash java/build_and_test.sh` passou com as quatro suítes em 41 s.
- **Revisão de contexto limpo do ramo (2026-12-10, veredito "com ressalvas"):** o revisor rodou o build e as suítes no commit `fe61a62` e um `mvn -Prelease deploy` offline com uma chave ed25519 descartável (o signer BouncyCastle assinou os 4 arquivos). Achados tratados, cada correção com teste que falha antes e passa depois: um `Content-Length` malformado (`abc`, ou maior que um `long`) chegava ao chamador como `NumberFormatException` crua do JDK, e agora é `SimutException` (teste novo; antes, `NumberFormatException: For input string: "abc"`); o `registry.close()` podia passar do prazo porque o fechamento do `HttpClient` esperava o logout em andamento, e agora o abandona (`shutdownNow`): com uma chamada segurando o aparelho, 5.000 ms, contra 9.700 ms antes; o Javadoc do `close()` tinha se descolado do método; o `register` não dizia que o uid é o serial da placa, e o MANUAL usava um uid de exemplo que nunca bateria; o portão 10 passou a conferir que cada JAR traz o que o nome diz (um JAR vazio dá exatamente um achado). Um teste novo prova que, depois de um corte por tamanho ou por prazo, a chamada seguinte abre outra conexão e funciona.
- **Exemplo, revisão de segurança (2026-12-10):** a revisão reproduziu um `PUT` sem autenticação que mudou os limites de alarme de um aparelho, sem registro de quem o fez; 260 `PUT`s em paralelo que fizeram um webhook legítimo esperar 45,5 s; 60.000 webhooks com uids aleatórios que gravaram 27 MB de log em 8 s; uma leitura datada no futuro que tomou o lugar da verdadeira; e a página de erro HTML do Tomcat, com a versão e as pilhas. Com as correções, `python3 examples/tomcat11-postgresql/run_e2e.py --postgres 16 18` deu 155/155 checagens, com três ciclos de redeploy em cada PostgreSQL. O arnês novo contra o código anterior reprovou 19 de 64 checagens da API do front e, no webhook, exatamente as duas checagens novas (a leitura do futuro gravada; 200 linhas de log para 100 recusas).
- **Laboratório:** o `s17` passou a copiar o `pom.xml` para a árvore mínima (o script lê dele a data do JAR; sem ele o teste reprovou com `não foi possível ler .../java/pom.xml`). O `s16` e os outros testes do `stop_lab.sh` agora mostram a saída do script quando ele sai com erro: a falha intermitente dizia só `1 != 0`.

## Medições na bancada física (2026-12-10, Pico W, candidata 0.1.0)

- **Placa:** a mesma Pico W (`E6642815E34C1824`, firmware `3.0.4-pro`, `env=release`, nome `SIM0025`), em `192.168.3.24:8080`, por HTTP e, no fim, por HTTPS. A outra Pico da bancada não foi tocada: todo comando do `picotool` levou `--ser`, e ela manteve o número de dispositivo USB a sessão inteira.
- **Código:** o do commit `670e47a`. O commit seguinte, `1234cbf`, só acrescentou Javadoc: comparados sem comentários, os quatro arquivos que ele muda têm o mesmo código. As suítes rodaram com a correção do contador do `BenchKeepAlive` (abaixo). Antes da placa, `bash java/build_and_test.sh` passou as cinco suítes: unidade e fuzz, comportamento, limites de transporte, ciclo de vida do registry e integração contra o simulador.
- **Backup e restauração da flash (2.097.152 B):** duas leituras idênticas antes, SHA-256 `4ab140aac62549e71d7c519481d24a801a5ffd47c96131ed13e3cbce326fc84a`. Restauração ao final (carga em 31,1 s) com releitura **idêntica byte a byte**; a placa voltou em HTTP em 25,8 s, com o nome `SIM0025` e sem TLS. A restauração desfez as senhas da bancada, o certificado, o DNS falso e o destino de telemetria que o exemplo usou.
- **`SimutBenchVerificationTest`:** passos 1 a 6b aprovados, como em 2026-12-09, com CRC de configuração `A42A208F` no início.
- **`SimutBenchReviewTest`:** passos 1 a 4, 5a e 6 aprovados; 5b não exercitado.
  - Passo 2: a placa cortou a manutenção para 30 dias (2.591.999 s restantes na leitura seguinte).
  - Passo 4: depois do ensaio com `reboot:true`, a chamada seguinte levou 33 ms, contra 840 ms de uma chamada com login.
  - Passo 5a: a placa fechou a conexão ociosa 5.002 ms depois da resposta; 3 de 20 POSTs puros falharam e 20 de 20 pelo SDK responderam, com 2 reenvios.
  - Passo 5b: 40 de 40 POSTs puros e 40 de 40 pelo SDK, 0 reenvios e 0 erros do segundo cliente: a corrida não aconteceu, e o relatório diz `NOT EXERCISED`.
  - Passo 6: cliente fechado recusado em 0 ms; a troca no `register()` fez a coleta seguinte buscar a placa de novo.
  - A execução acima é a terceira. Na primeira, o 5a saiu `NOT EXERCISED` com 0 reenvios e 5 falhas puras: o contador do teste só via `send`, e o SDK passou a mandar por `sendAsync` (o `boundedSend`), então os reenvios aconteciam sem ser contados. A segunda, já com o contador corrigido, deu o 5a com 2 reenvios e parou no passo 6 com `NoClassDefFoundError`: um build rodou ao mesmo tempo e apagou `java/target` debaixo da JVM.
- **`BenchKeepAlive`, a correção do instrumento:** o `CountingClient` passou a contar também `sendAsync` e a registrar o status por um `BodyHandler` que envolve o original. Sem ela, o `SimutBenchTouchTest` reprovou com `answers were []`, embora o SDK tivesse recebido `503` e `200`.
- **`SimutBenchAlarmLimitTest`:** 9 de 9 no slot 0 (DS18B20), com os mesmos valores das sessões de 2026-12-09, e o slot voltou ao que era: alarme desligado, manutenção 0 s, `temp` de 0,9 a 1,0.
- **`SimutBenchTouchTest`, por HTTP:** o toque fez o `commit_all` em ensaio responder `503 Display in use` com `Retry-After: 5` em 45 ms, e `200` de novo 5.105 ms depois do toque. Com 3 retentativas, o SDK recebeu `[503, 200]` e terminou em 5.055 ms, com 1 reenvio de keep-alive; sem retentativas, `SimutBusyException(retryAfter=5)` em 21 ms; com um toque a cada 3 s e 2 retentativas, desistiu aos 10.062 ms com `[503, 503, 503]`.
- **`503 NTP not synced` (`SimutBenchNtpTest`):** com o DNS apontado para `192.0.2.1` e `192.0.2.2` por `commit_all` (a placa reiniciou e voltou em 51,2 s), `/api/status` disse `ntp 0` nas três leituras, aos 61 s de uptime. `renameSensorsLive` saiu em 22 ms como `SimutApiException(503)`, com 4 retentativas configuradas, e a resposta crua não trouxe `Retry-After`. Depois, por HTTPS, o mesmo em 26 ms.
- **HTTPS (`SimutBenchHttpsTest`):** par EC P-256 autoassinado (SAN `IP:192.168.3.24`, válido por 30 dias, só no scratchpad da sessão) instalado por `POST /api/tls` com `tools/install_tls_cert.py` do [`simut`](https://github.com/angeloINTJ/simut). A placa voltou servindo TLS em 50,7 s (com o DNS falso, o boot demora mais) e o HTTP simples deixou de responder. Passos 0 a 7 aprovados: o trust store padrão do JDK recusa o certificado; o cookie de sessão sai com `Secure`; o SDK entra com o certificado fixado; a placa responde `400` à senha com U+20AC e o SDK a recusa antes; a troca forçada e a voluntária com senhas Latin-1 funcionam, e o digest UTF-8 da mesma senha leva `401`; no keep-alive por TLS, a placa fechou a conexão ociosa em 5.046 ms, 5 de 20 POSTs puros falharam e 20 de 20 pelo SDK responderam, com 2 reenvios.
- **Paridade OpenAPI (`tools/bench_openapi_parity.py`):** por HTTP com o relógio acertado, 11 de 11 (a sonda do `503` de `/api/calib` foi pulada); por HTTP com `ntp 0`, 13 de 13, com o `/api/calib` respondendo `429` à primeira sonda e `503` à segunda, como a ferramenta espera; por HTTPS com `ntp 0`, 12 de 12.
- **Exemplo Tomcat 11 + PostgreSQL contra a placa:** o arranjo de 2026-12-09 (Tomcat 11.0.30 com Temurin 21.0.13.1 no endereço da rede local, PostgreSQL 18.7, conta de serviço `server`), com o código novo do exemplo: a API do front fechada pelo token, o `429` e os erros em JSON. Na segunda execução, 13 de 13:
  - o `commit_all` com `t_srv`, `t_port`, `t_path` e `a_path` vazio, o passo 7 novo do README do exemplo, respondeu `200` com `applied` `alarm_tel` e `telemetry`, sem reiniciar, e `/api/config` mostrou o destino novo, `t_mode` `0` e `a_en` ligado;
  - a telemetria da placa chegou ao banco: 7.856 leituras em 8 canais, em 13 POSTs vindos de `192.168.3.24`;
  - o `X-SIMUT-Cfg` equalizou o banco com a placa: CRC `4A69D746`, 5 sensores ativos e 6 usuários;
  - o `PUT` de limites, com o token, mudou a placa (`temp` de 0,9 a 1,0 para −0,1 a 2,0, `200`, `applied: ["alarms"]`), e os limites novos voltaram ao banco pelo webhook;
  - a 2ª linha entregou `maint_on` e `maint_off` (usuário `server`, canal `tSTM0009`) para a janela aberta e fechada pela API, e nenhum `alarm_lim` pela mudança de limite feita pela API;
  - o undeploy não deixou thread do SDK nem class loader (4 threads e 1 loader com o exemplo no ar; nenhuma e 0 depois), e os logs do Tomcat não têm linha `SEVERE`.
- **A primeira execução do exemplo reprovou pelo README (1 de 3):** ela seguiu o passo 7 antigo, que trazia comandos de console "segundo a ajuda do firmware", sem tê-los rodado. A placa respondeu `Unknown command` a `conf tel server`, `conf tel port`, `conf tel path`, `conf tel mode json` e `alarm set on`, e disse que as configurações ficam na interface web. O passo 7 agora usa a API ou a interface web. O passo 6 cita `show system info` para achar o serial: na placa, a saída desse comando trouxe o serial.
- **Segredos:** as senhas ficaram em arquivos `0600` no scratchpad e chegaram aos testes por variável de ambiente. Os 29 logs da sessão e os 3 do Tomcat do exemplo, varridos contra as quatro senhas (a do admin, a da `server`, a temporária e a do PostgreSQL) com controle positivo, não contêm nenhuma. O token da API foi gerado a cada execução e não ficou gravado em disco, então não entrou na varredura.

## Figuras desenhadas pelo código (2026-12-10, host)

As figuras da documentação seguem o padrão do repositório público [`simut`](https://github.com/angeloINTJ/simut): nenhuma é desenhada à mão. Tudo nesta seção rodou nesta máquina, sem placa.

- **Construtor (`tools/svg_angulo.py`):** subconjunto do construtor do `simut` público (commit `7a178d9a`, MIT, mesmo autor). Os 29 testes de `tools/test_svg_angulo.py` fixam cinco sequências de chamadas e as larguras de texto nos bytes que o construtor do `simut` produziu. Antes do módulo existir, falharam com `ModuleNotFoundError`; 19 de 20 mutantes foram pegos, e o 20º não muda o comportamento com o arquivo real.
- **Gerador (`tools/diagramas.py`):** 4 figuras, 8 arquivos SVG de 832 px (um por tema, 64.674 B ao todo), 123 padrões em 15 fontes, 70 lugares em 8 documentos. Os 105 testes de `tools/test_diagramas.py` foram escritos antes de cada figura ou correção e falharam antes dela (antes da equalização, 1.302 falhas e 102 erros; antes das correções de robustez, 261 falhas e 4 erros); depois, todos passaram.
- **Controles fora dos testes:** numa cópia da figura do login, "10 s" trocado por "11 s" deu exatamente 1 achado do `--check`, com saída 1; numa cópia da figura da chamada, "256" trocado por "255", também 1.
- **Determinismo:** o `--write` com `PYTHONHASHSEED` 1 e 2 deu os mesmos bytes, iguais aos versionados, e a figura da equalização não mudou um byte das três anteriores.
- **Tempo:** o portão 8 foi de 5,2 s a 51,6 s (252 testes), e o `ci_local.py` inteiro, de 3 min 36 s a 4 min 23 s. Ler cada fonte uma vez por desenho tirou o portão 8 de 59,6 s para 44,8 s sem mudar um byte das figuras; os controles de robustez acrescentaram 7 s.
- **O que o código desmentiu no caminho:**
  - O esboço ASCII do MANUAL §1 dizia HTTPS entre o front e o backend, que o exemplo não exige; a figura que o substituiu não diz.
  - O token da API é do servidor do front ou do proxy reverso, nunca do JavaScript do navegador; a figura diz isso.
  - "Node.js 20+ no build" não tinha fonte e saiu.
  - "A mesma placa é relida no máximo uma vez a cada 5 s" não vale para a releitura que entra na fila durante outra: o registry marca o fim de cada releitura, e essa releitura seguinte não espera. As figuras da arquitetura e da equalização dizem agora o que o código faz, e três padrões exigem essa regra da fonte.
- **Revisão de contexto limpo, em duas frentes (veredito "com ressalvas" nas duas):**
  - **Fatos e legendas:** cada afirmação visível das quatro figuras e das 70 legendas foi lida contra o código. O `--check` cobre nomes e números, não a prosa, e 10 afirmações diziam mais do que o código faz. As principais: quem chama `syncIfConfigChangedAsync` é o webhook, na thread do pedido, e não o registry; a resposta não espera a releitura, e o código não garante mais que isso; nos 5 s depois de uma releitura, um CRC novo é descartado, e não adiado; o navegador não roda Node.js nem guarda o token, e a figura ganhou o servidor do front ou proxy reverso que o guarda; o webhook do lab não é o do exemplo. As 10 foram corrigidas, com 5 testes que fixam os textos novos.
  - **Gerador e testes, por mutação:** de 93 mutantes, 41 sobreviveram, e algumas mudanças reais das fontes passavam com 0 achados: uma tabela em minúsculas sumia da figura; a 2ª de três respostas iguais podia mudar; o carimbo do cooldown podia sair de `run()`; sete guardas comparavam dois literais e nunca disparavam; `rgb()`, `oklch()`, nome de cor e `stroke=` passavam no verificador de SVG. Depois das correções, 35 dos 41 morrem, e os 22 mutantes das checagens novas também; três deles foram refeitos depois da junção com as correções de texto e morreram, com o controle sem mutação passando. Ficam 6 sem controle: dois ramos do `<picture>` (fonte clara ou `src` sozinhos, que a checagem do texto exato ainda pega com outra mensagem), um do construtor e três guardas de layout. Ainda leem de comentário Java: "2nd line", "TLS", "certificate pinned" e "Only the TCP peer address".
- **Python:** as ferramentas declaram Python 3.10+ ([MANUAL §2](MANUAL.md#ambiente-suportado)), conferido só pelo mypy com `--python-version 3.10` e pelo `ast`; os testes rodaram no Python 3.14.4 desta máquina, e o CI usa 3.14. Nenhum interpretador 3.10 rodou os testes.
- **Não medido:** como o GitHub mostra as figuras fora do README da raiz. O `simut` mediu a coluna do README, 838 px, em 2026-11-07; a de um `.md` em `docs/` ou num subdiretório não foi medida. As figuras foram vistas em capturas do Chrome headless sobre os fundos do GitHub (`#ffffff` e `#0d1117`), não no GitHub.

## Medições no host e no simulador (2026-12-09, depois da revisão)

| Item | Medição / Resultado | Comando |
|---|---|---|
| Lint e tipagem Python | `ruff 0.17.6` e `mypy 2.4.1` (`--python-version 3.10`) limpos em 17 arquivos; `--selftest` 41/41 | `python3 tools/check_python_quality.py --selftest` |
| Segredos | 69 arquivos varridos (rastreados e não rastreados não ignorados), 0 segredos; `--selftest` 109/109 | `python3 tools/scan_secrets.py --selftest` |
| Contrato OpenAPI 3.1 | 16 operações, 48 schemas (+22 inline), 49 casos positivos e 75 negativos, 50 regras | `python3 openapi/validate_openapi.py` |
| Mutantes OpenAPI | 330/330 pegos pela regra certa, 50/50 regras com mutante, 23/23 controles; 4,4 s | `python3 tools/check_openapi_mutants.py` |
| Suíte do simulador | 66 testes, zero warnings (runner estrito), 42,5 s | `python3 tools/run_strict_unittest.py simulator` |
| SDK Java (`--release 17 -Xlint:all -Werror`) | Compilação limpa; `simut-sdk-0.1.0.jar` = `53.148 B` com o `javac` 21.0.13.1; unitário/fuzz (16 casos, um deles com 200.000 limites de alarme contra a gramática do firmware), comportamento contra aparelho falso (40) e integração contra o simulador (10) aprovados | `bash java/build_and_test.sh` |
| Paridade SHA-256 Python ↔ Java | 6 vetores idênticos, 2 conferidos contra um vetor independente, U+00FF aceito e U+0100 e U+20AC recusados | `python3 tools/check_sha256_parity.py` |
| Build Maven | Maven 3.9.16 com JDK 21.0.13.1 (2026-12-09) e com JDK 17.0.21.1: `clean package` sem erro com `-Xlint:all -Werror`, compilando também os testes de bancada; um mutante com tipo cru em `SimutJson` para em `COMPILATION ERROR` | `JAVA_HOME=<JDK 21> mvn -q -f java/pom.xml clean package` |
| shellcheck | `0.11.0`, 0 achados nos 3 scripts | `shellcheck java/build_and_test.sh lab/start_lab.sh lab/stop_lab.sh` |
| Imagem Docker do simulador | Docker 29.1.3, Compose 2.40.3, buildx 0.30.1. Build das duas imagens em 8,6 s (177 MB cada; só `simut_sim.py` em `/app`, do root e sem escrita para o usuário do contêiner). Processo com uid 10001 (`simut`) visto de dentro e do host; portas publicadas em `127.0.0.1:18081` e `127.0.0.1:18082`, as únicas que o host escuta. Pelo IP de rede do host (192.168.3.31), 18081 e 18082 recusam a conexão, enquanto um ouvinte de controle em `0.0.0.0` conecta. Contra os contêineres: integração do SDK aprovada no `simut-1`, 11 de 11 respostas do `simut-2` conferem com o contrato e a conta `servidor` loga com `perms=7945`. Contêineres, rede e imagens removidos ao final | `docker compose -f simulator/docker-compose.yml up -d --build` |
| JDK 21, o do ambiente suportado | Em `90697a4`, com `-Werror`, o `javac` 21 recusava o SDK (o `-Xlint:serial` do 21 acusa os campos de `SimutRejectedException`), no `build_and_test.sh` e no `mvn package`; corrigido em `a64cf45`. Desde então o `ci_local.py` roda todos os portões com um JDK 21 (aqui o Temurin 21.0.13.1+2) primeiro no `PATH` e reprova sem ele; os 7 mutantes das regras novas foram pegos pelo teste certo | `python3 tools/ci_local.py` |
| Runtimes Java 21, 17 e 25 | JAR e testes compilados pelo `javac` 21.0.13.1 (`--release 17`); as três suítes passaram nos runtimes `21.0.13.1` (35 s), `17.0.21.1` (35 s) e `25.0.5.1` (26 s) em 2026-12-09 (só há JRE do 25 nesta máquina, então o build com ele não foi testado) | `JAVAC_BIN=<JDK 21>/bin/javac JAVA_BIN=<runtime>/bin/java bash java/build_and_test.sh` |
| Documentação | 14 `.md`, 103 links e 27 âncoras, 0 achados; `--selftest` 35/35 | `python3 tools/check_docs_index.py --selftest` |
| Autotestes de `tools/` | 76 testes (runner do CI e a escolha do JDK 21, runner estrito, paridade com a placa, paridade SHA-256, o texto do contrato, o DDL do exemplo igual ao do MANUAL e os parsers do `run_e2e.py`, todos sem placa e sem JVM) | `python3 tools/run_strict_unittest.py tools "test_*.py"` |
| Laboratório | 67 testes, 78,2 s; página carregada no Chrome headless contra o lab real antes da revisão do ramo (scripts rodaram com dados vivos, estilo e fonte embutida aplicados) | `python3 tools/run_strict_unittest.py lab test_lab.py` |
| Intermitência da integração Java | Causa: o simulador respondia HTTP/1.0 e fechava a conexão sem `Connection: close`, e o JDK reusava a conexão morta (`header parser received no bytes`). Reproduzida em 1 de 12 POSTs com servidor que fecha na fronteira de ociosidade; depois da correção (simulador HTTP/1.1 keep-alive + reenvio único no SDK), 6 de 6 execuções verdes | `bash java/build_and_test.sh` (3 + 3 execuções) |
| Prova de que os testes mordem | Cada correção desta rodada foi rodada contra o código anterior (falha) e o novo (passa); mutantes do SDK 8/8 pegos, do runner estrito 6/6, do `ci_local.py` 2/2 e, depois, os do JDK 21 no `ci_local.py` 7/7, os da posse do `HttpClient` e do registry fechado 8/8 e os dos parsers do `run_e2e.py` 3/3; na revisão do ramo, os do escritor de limites do SDK 5/5 e o da regra de inteiros do simulador 1/1; na terceira revisão, 8 do SDK, 16 do simulador, 19 do laboratório, 9 do texto do contrato e 40 do scanner de segredos, cada um pego pelo teste certo | scripts no scratchpad da sessão (não versionados) |

## Exemplo Tomcat 11 + PostgreSQL (2026-12-09, host e simulador)

O [exemplo](../examples/tomcat11-postgresql/README.md) é o backend que um programador copia para o ambiente suportado. O [`run_e2e.py`](../examples/tomcat11-postgresql/run_e2e.py) o prova de ponta a ponta.

- **Ambiente:** Ubuntu 26.04.1 LTS; Tomcat 11.0.30 (tarball da Apache), num `CATALINA_BASE` próprio em portas livres de `127.0.0.1`; Temurin 21.0.13.1+2; Maven 3.9.16; PostgreSQL 16.16 e 18.7 (imagens Docker oficiais). No papel do aparelho, o simulador do repositório (firmware `3.0.4-pro`), mais um aparelho falso que leva 6 s para responder.
- **Resultado:** `python3 examples/tomcat11-postgresql/run_e2e.py --postgres 16 18` deu 105/105 checagens. Para cada PostgreSQL:
  - o webhook grava, equaliza por `X-SIMUT-Cfg`, não duplica num reenvio e pula um registro inválido sem recusar o lote;
  - ele recusa os sete casos com o status e o código certos, sem gravar nada;
  - a API devolve exatamente as chaves dos tipos TypeScript do README;
  - o webhook mais lento respondeu em 20 ms, e contra o aparelho de 6 s a resposta saiu em 4 ms;
  - o `PUT` com o display em uso deu `503` com `Retry-After` depois de segurar a thread por 15,0 s;
  - o aparelho fora do ar deu `502 device_unreachable`;
  - em cada um dos três undeploys houve logout no aparelho, e não sobraram threads do SDK, class loader da aplicação nem aviso de vazamento do Tomcat.
- **O instrumento, conferido:**
  - Cada checagem de undeploy tem controle positivo: com a aplicação no ar, ela precisa ver a sessão, as threads do SDK e um class loader.
  - O contador de class loaders (`jcmd GC.class_histogram`) achou um vazamento que o Tomcat não acusa. Com o campo `raw` dos eventos escrito por `JsonNode.toString()`, que guarda um buffer num `ThreadLocal` da thread do Tomcat, sobrou 1 class loader depois do 1º undeploy e 2 depois do 2º. Com o `Http.MAPPER`, que não usa `ThreadLocal`, sobraram 0 em todos.
  - O mesmo vale para a correção do `HttpClient` no SDK. Antes dela, `HttpClient-1-SelectorManager` e três workers seguiam vivos depois de cada undeploy (`jcmd Thread.print`). Depois, nenhum.
  - A regex de aviso de vazamento foi conferida contra as quatro mensagens do Tomcat 11.0.30 (`LocalStrings.properties` do `catalina.jar`). O Tomcat do arnês roda em inglês: um rascunho procurava as mensagens em inglês num Tomcat que escrevia em português.
  - Uma revisão de contexto limpo achou três checagens que não podiam falhar:
    - a do aviso por ciclo lia a cauda do log de acesso;
    - a dos limites aceitava mínimo e máximo trocados;
    - as recusas não procuravam o que um POST recusado teria gravado.

    As três foram corrigidas, e `tools/test_example_e2e.py` (8 testes) pega cada uma reintroduzida: 3 de 3 mutantes.
  - A duração do toque foi pedida num campo que o simulador ignora (`{"seconds": 25}`). A checagem falhou e apontou o erro, que o MANUAL também tinha.
- **Conferido fora do arnês:**
  - `createuser --pwprompt`, `createdb --owner` e `psql -f sql/schema.sql` num PostgreSQL 18.7: as cinco tabelas.
  - O `simut.env.example` lido pelo systemd (`systemd-run --user -p EnvironmentFile=`).
  - Os pacotes do Ubuntu 26.04 por `apt-cache policy`: `openjdk-21-jdk` 21.0.13.1, `tomcat11` 11.0.27, `postgresql` 18, `maven` 3.9.12. Não foram instalados (sem sudo); o layout do `tomcat11` foi lido do `.deb`.
  - Os tipos TypeScript, com o `tsc` 5.9.3 `--strict`.
- **Não rodou:** o pacote `tomcat11` do Ubuntu, os comandos do console do aparelho que o README cita (`conf tel ...`, `alarm set on`) e o exemplo contra uma placa.

## Segunda revisão (2026-12-09, host e simulador)

- **Como foi feita:** quatro revisões de contexto limpo, uma por área (SDK, simulador, laboratório, contrato e portões), confirmaram 30 achados por reprodução ou pela leitura do firmware `v3.0.4-pro`. Quatro implementadores corrigiram cada área num worktree próprio, cada correção com um teste que falha no código anterior e passa no novo; as correções conferidas por mutação reintroduzem a falha e o teste certo reprova. A lista está no [`CHANGELOG.md`](../CHANGELOG.md).
- **Integração:** o conjunto reprovou uma vez, no portão 9: um teste do laboratório partia de que o aparelho aceita o login com outra caixa (`ADMIN` como `admin`), o que só o simulador antigo fazia; o firmware compara o nome exato (`PasswordCheck.h`). O teste saiu, e o mutante que ele mirava ficou registrado como equivalente sob as regras do firmware.
- **Medições que a revisão citou:**
  - Simulador: 16 conexões novas ao mesmo tempo, a mais lenta levou de 1,01 a 1,05 s com a fila de `listen` em 5 e 0,00 s com 128 (5 rodadas).
  - Laboratório: 300 conexões com pedido incompleto subiam as threads de 29 para 339 e nenhuma fechava em 20 s; depois, de 30 para 71 (JDK 25) e 72 (JDK 17), todas fechadas entre 7,3 e 10,3 s.
  - SDK: `close()` com uma chamada dormindo numa retentativa de `Retry-After: 3` levava 2,8 s; agora volta em milissegundos.
- **Limite:** nada desta revisão rodou na placa. As premissas de firmware vêm do código-fonte; as da bancada anterior (corte do leitor de `users.actions`, barreira `409`, `503` com e sem `Retry-After`) continuam valendo para o que já foi medido.

## Revisão do ramo e achados das correções (2026-12-09, host e simulador)

- **Como foi feita:** uma revisão de contexto limpo do ramo `fix/second-review`, por área, procurou o que as correções da segunda revisão ainda deixavam passar. Cada achado confirmado foi corrigido com um teste que falha no código anterior e passa no novo. Durante essas correções apareceram três achados novos, tratados do mesmo jeito: o formato dos limites de alarme no SDK, a leitura desses limites no simulador e os números aceitos pelo laboratório. A lista está no [`CHANGELOG.md`](../CHANGELOG.md).
- **Medições desta rodada:**
  - Limites de alarme no SDK: com o escritor antigo, a integração contra o simulador corrigido recebeu `HTTP 400 {"error": "Alarm limit is not a number"}` para `0.1 + 0.2`. O fuzz de 200.000 valores contra a gramática do firmware reprovou no primeiro valor de 16 dígitos (`15.710780668003466`), e o teste de comportamento viu `[0.30000000000000004,21.11111111111111]`, `5.0E-4` e `1.0E7` no corpo do pedido. Cinco mutantes do escritor novo reprovam, cada um num teste diferente.
  - Decimal mais curto de um `float`: nos 584.919.020 floats positivos de 1e-6 a 1e15, o `Float.toString` do JDK 25 deu um decimal que volta ao mesmo float por `(float) Double.parseDouble`, como o firmware lê (39 s). O SDK não depende disso: procura o menor número de dígitos e confere cada candidato, porque o `Float.toString` do JDK 17 usa outro algoritmo.
  - Simulador: o teste do texto do número falha 15 vezes no simulador anterior (`cf401ef`) e passa no novo; um mutante sem a regra de inteiros reprova exatamente os 2 casos de 16 dígitos.
  - Laboratório: os 7 casos novos de número falharam no código anterior. O texto `"7168"` criou conta com `200`; `"+1"` e `"٧١٦٨"` chegaram ao aparelho, que respondeu `422 users.dup`; `"60"`, `"+60"` e `"٦٠"` abriram manutenção de 60 s; o par 5 e 5,0000001 chegou ao aparelho.
  - Laboratório, teto de threads: com 31 conexões paradas um pedido real é atendido na hora; com 32 ou 33 ele espera de 7,5 a 10,5 s; com 32 conexões e o pedido 0,5 s depois, a conexão do pedido foi fechada sem resposta (2 de 2). Na enxurrada do teste, em 21 rodadas (JDK 25, 16 CPUs), o lab em repouso tem 30 threads e o pico fica de 40 a 43 acima disso; o teste aceita até 48 a mais nesta máquina: 32 do teto do pool, 13 do `ParallelGCThreads` (lido da JVM) e 3 de folga para o JIT.
- **Lacunas conhecidas, não corrigidas:**
  - Contrato: em 10 schemas que os achados não citam, 28 de 35 remoções de uma restrição ainda passam pelos portões (`AuthError` 3, `CalibUpdateResponse` 3, `CommitConflictError` 1, `LoginSlotsFullError` 5, `LoginSuccessResponse` 1, `ScanStartedResponse` 2, `StatusOkResponse` 2, `UserActionAdd` 3, `UserActionById` 3, `UserActionPin` 5); têm campos opcionais ou não são todos fechados. Remover um único membro de um `enum` não tem mutante.
  - Simulador: guarda os limites em `double` e os devolve com todos os dígitos, e a placa em `float`, com duas casas em `/api/sensors` e uma em `/api/alarms`; encerra na hora a sessão de conta apagada, e a placa só quando alguém apresenta o token. As duas estão em [`simulator/README.md`](../simulator/README.md).
  - Laboratório: o teto de 32 threads tem o custo medido acima.

## Terceira revisão (2026-12-09, host e simulador)

- **Como foi feita:** quatro revisões de contexto limpo da `main` em `d573e91`, uma por área (SDK, simulador, laboratório, contrato e ferramentas). O integrador conferiu cada achado de novo, no código ou no firmware `v3.0.4-pro`, e reproduziu os que dava: ficaram 18, nenhum de segurança. Dois não se confirmaram: a falta de prazo por portão no `ci_local.py` (não há caminho concreto de travamento: as threads dos testes Java são daemon ou encerradas num `finally`) e o `{"busy":true}` da varredura de sensores (o SDK devolve o resultado da varredura em curso, o que é aceitável). Quatro implementadores corrigiram cada área num worktree próprio, sem commitar; cada área entrou no ramo `fix/third-review` só depois de o `ci_local.py` passar com o patch aplicado num worktree limpo. A lista está no [`CHANGELOG.md`](../CHANGELOG.md).
- **Reproduções antes da correção:**
  - SDK: contra o simulador, depois que um segundo login da mesma conta tomou a sessão, `changeForcedPassword` deu `403` em 2 de 2 chamadas. Dos 7 testes novos, os 6 que provam correção reprovam no código anterior (os de `lux(ChannelLimit)` nem compilam); o sétimo fixa o comportamento do slot inativo, que já era assim e agora está documentado.
  - Simulador: a sonda da revisão mostrou `"tz":"-5"` em `rejected`, `"active":0` com o alarme ainda ligado, `p:[3]` com `400`, `maint:-0.5` fechando a janela e `[327.66,327.66]` virando `[327.6, 327.66]`. Os 9 testes novos falham 41 vezes no simulador anterior.
  - Laboratório: com a pasta de dados sem escrita, o webhook e o sync respondiam `200` e o trace dizia "gravado"; `{"name":true}` renomeava o sensor para "true"; `"0x1p2"` virava 4 °C; `%2531` chegava ao aparelho `…1`; 64 conexões abandonadas gravavam 168 KB de pilhas; `LAB_PORT=08090` fazia o script derrubar o lab depois de 40 s. Os 8 testes novos e as checagens novas da sonda Java reprovam no lab anterior.
  - Contrato: 9 dos 10 testes novos de texto falham no contrato anterior; o décimo é o controle de que `name` e `serial` seguem fora de `required`.
  - Segredos: seis segredos em formato real (Stripe, OpenAI, npm, GitLab, SendGrid, webhook do Slack) passavam com saída 0, e o `--selftest` com os casos novos e os padrões antigos dava 91/109 (18 mutantes escapavam).
- **Mutação:** cada correção reintroduzida reprova exatamente os testes dela: 8 mutantes no SDK, 16 no simulador, 19 no laboratório, 9 no texto do contrato e 40 no scanner de segredos.
- **Revisão de contexto limpo do ramo:** dois revisores, COM RESSALVAS, nada bloqueante. Corrigido a partir dela, cada item com teste que falha antes e passa depois e mutação:
  - Laboratório: com a gravação bloqueada, o webhook com `X-SIMUT-Cfg` novo respondia `500` sem disparar a sync, e o lab esperava em vão (10 s) pelo cfg novo nas duas formas de bloqueio; agora a sync roda e o `500` sai depois. O `panel-edit` respondia `200` com `crcChanged: true` com a pasta bloqueada; agora responde `500 DbStateWriteFailed`. Suíte do lab: 67 testes, 78,2 s.
  - SDK: num cliente sem sessão e sem troca pendente, `changeForcedPassword` fazia 2 logins e 2 pedidos; agora 1 e 1.
  - Este documento dizia 88/106 para o `--selftest` com os padrões antigos; medido de novo, são 91/109 (os 3 casos de limite entraram depois).
  - O README do simulador registra duas divergências que a revisão achou caladas: escapes dentro de inteiros e interruptores entre aspas e `pin_kb`/`pin_alpha` acima de 255.
- **Não verificado nesta rodada:** nada rodou na placa. O `403` de `force_chpass` sem sessão, a leitura de inteiros e interruptores entre aspas, os pinos completados, o `maint` negativo e a mínima reescrita no topo da faixa vêm do código-fonte da `v3.0.4-pro`. A revisão também não cobriu: o contrato contra o firmware em `commit_all`, `/api/action` e `/api/calib`; a qualidade das asserções do `lab/test_lab.py` e da suíte do simulador; estresse de concorrência e fuzz próprio do `SimutJson`; e as afirmações do MANUAL sobre o SDK, uma a uma.

## Medições na bancada física (2026-12-09, Pico W, código final e exemplo Tomcat)

- **Placa:** a mesma Pico W (`E6642815E34C1824`, firmware `3.0.4-pro`, `env=release`, nome `SIM0025`), em `http://192.168.3.24:8080`, por HTTP. A outra Pico da bancada não foi tocada: todo comando do `picotool` levou `--ser`.
- **Código:** o do commit `a6a99b8`, no ramo `fix/target-environment`. O commit seguinte, `555b1ef`, tirou as referências ao firmware fechado e mudou só comentário, docstring e documentação: o código ficou idêntico. `bash java/build_and_test.sh` compilou o JAR e passou as suítes de unidade, de comportamento e de integração contra o simulador antes da placa.
- **Backup e restauração da flash (2.097.152 B):** duas leituras idênticas antes, SHA-256 `afbfdcad268d33abc77166c695376ed25b88d13d41d30a4dc05a9b7d6e05ac8d`. Restauração ao final com releitura **idêntica byte a byte**; a placa voltou em HTTP em 23,7 s. A restauração também desfez as senhas da bancada e o destino de telemetria que o exemplo usou.
- **`SimutBenchVerificationTest`:** passos 1 a 6b aprovados: troca forçada do admin, conta `server` (`perms=7945`), ciclo de usuários com senha Latin-1, relogin depois do `403`, limites e manutenção ao vivo no slot 0, `sensor_scan` com 5 sondas, `renameSensorsLive` no DS18B20 do slot 0 e `renameSensors` com reboot real no slot 1.
- **`SimutBenchReviewTest`:** passos 1 a 4, 5a e 6 aprovados; 5b não exercitado.
  - Passo 4: depois do ensaio com `reboot:true`, a chamada seguinte levou 28 ms, contra 889 ms de uma chamada com login.
  - Passo 5a: a placa fechou a conexão ociosa 5.001 ms depois da resposta; 5 de 20 POSTs puros falharam e 20 de 20 pelo SDK responderam, com 3 reenvios.
  - Passo 5b: 40 de 40 POSTs puros e 40 de 40 pelo SDK, 0 reenvios e 0 erros do segundo cliente: a corrida não aconteceu, e o relatório diz `NOT EXERCISED`.
  - Passo 6: cliente fechado recusado em 0 ms; a troca no `register()` fez a coleta seguinte buscar a placa de novo.
  - A primeira execução parou no passo 5 com `401`: no meio dela, outra sessão do admin foi aberta para ler a configuração, e a placa mantém uma sessão por conta. A execução acima é a segunda, sem ninguém mais na placa.
- **`SimutBenchAlarmLimitTest`:** 9 de 9 no slot 0 (DS18B20), com os mesmos valores da [sessão anterior](#medições-na-bancada-física-2026-12-09-pico-w-limites-de-alarme), e o slot voltou ao que era: alarme desligado, manutenção 0 s, `temp` de 0,9 a 1,0.
- **Paridade OpenAPI (`tools/bench_openapi_parity.py`), por HTTP:** 11 de 11 respostas conferem com o contrato. A sonda do `503` de `/api/calib` foi pulada porque o relógio estava acertado: ela só roda com `ntp 0`.
- **Não rodaram de novo:** HTTPS, NTP e toque. As últimas execuções deles estão na [sessão da revisão](#medições-na-bancada-física-2026-12-09-pico-w-depois-da-revisão).
- **Exemplo Tomcat 11 + PostgreSQL contra a placa:** Tomcat 11.0.30 com Temurin 21.0.13.1 ouvindo no endereço da rede local (`192.168.3.31`), PostgreSQL 18.7 (imagem Docker oficial) e o `simut.war` do exemplo com a conta de serviço `server`. O arnês cadastrou a placa em `simut_devices`, apontou a telemetria dela para o Tomcat por `commit_all` (`t_srv`, `t_port`, `t_path` `/simut/webhook/simut` e `a_path` vazio; a 2ª linha já estava ligada) e forçou o envio com `tel_sync`. Na terceira execução, 12 de 12:
  - a telemetria da própria placa chegou ao banco: 32 leituras em 8 canais, com os POSTs da placa no log de acesso;
  - o `X-SIMUT-Cfg` equalizou o banco com a placa: CRC `CC059A4D`, 5 sensores ativos e 6 usuários;
  - o `PUT /api/devices/{uid}/sensors/0/alarms` do exemplo mudou a placa (`temp` de −0,1 a 2,0 para −1,1 a 3,0, `200`, `applied: ["alarms"]`), e os limites novos voltaram da placa ao banco pelo webhook;
  - a 2ª linha entregou `maint_on` e `maint_off` (usuário `admin`, canal `tSTM0009`) para uma janela de manutenção aberta e fechada pela API da placa, e nenhum `alarm_lim` pela mudança de limite feita pela API: o firmware só posta esse evento para a edição no display;
  - o undeploy não deixou thread do SDK nem class loader (4 threads e 1 loader com o exemplo no ar; nenhuma e 0 depois), e os logs do Tomcat não têm linha `SEVERE`.
- **As duas primeiras execuções reprovaram pelo arnês, não pelo exemplo:**
  - Na primeira (6 de 9), o arnês calculou a partir dos limites da placa uma mínima acima da máxima. O exemplo recusou o pedido com `400 invalid_body` antes de falar com a placa, e as duas checagens que dependiam dele reprovaram junto. Nessa execução, a placa entregou 7.856 leituras em 11 POSTs, o que tinha guardado sem entregar.
  - Na segunda (7 de 9), a contagem de POSTs leu o log de acesso uma vez só, enquanto o `AccessLogValve` do Tomcat ainda guardava a linha no buffer: o log gravado ao parar mostrou 3 POSTs da placa, todos `200`. E a checagem da 2ª linha esperava um `alarm_lim` pela mudança feita pela API, evento que o firmware não posta. O arnês passou a esperar pela linha do log e a provar a 2ª linha pela janela de manutenção.
- **O que a bancada corrigiu na documentação:** o [`MANUAL.md`](MANUAL.md) e o contrato diziam que toda mudança de limite vira evento na 2ª linha. Agora dizem o que o firmware faz: a mudança de limite ou de bloqueio feita pela API não vira evento, e a janela de manutenção vira, venha de onde vier. O simulador só posta eventos de manutenção no `/_sim/panel_edit`, desvio registrado no [`simulator/README.md`](../simulator/README.md#divergências-conhecidas-do-firmware).
- **O arnês do exemplo contra a placa** ficou fora do repositório, porque muda a configuração da placa; os passos estão em [Como repetir esta bancada](#como-repetir-esta-bancada).

## Medições na bancada física (2026-12-09, Pico W, limites de alarme)

- **Placa:** a mesma Pico W da manhã (`E6642815E34C1824`, firmware `3.0.4-pro`, `env=release`, nome `SIM0025`), em `http://192.168.3.24:8080`, por HTTP. A outra Pico da bancada não foi tocada: todo comando do `picotool` levou `--ser`, e o número de dispositivo USB dela não mudou.
- **Backup e restauração da flash (2.097.152 B):** duas leituras idênticas antes, SHA-256 `4c2d8e51b62991f4dfe13ddf82ccb79772cf69545c6f58ef766b8eae6b184793` (difere dos backups da manhã porque a placa gravou logs e histórico desde então). Restauração ao final com releitura **idêntica byte a byte**; a placa voltou em HTTP em 21,2 s, com o nome `SIM0025`.
- **Acesso:** `system admin reset confirm` no console serial; o próprio teste fez a troca obrigatória da senha do admin.
- **`SimutBenchAlarmLimitTest` (`66d17e6`): 9 de 9 em 24 s**, no slot 0 (DS18B20). O alarme do slot ficou desligado do começo ao fim (já estava; o firmware não avalia o limite de um slot com alarme desligado, `AppManager_HistoryAlarm.cpp`), e o teste devolveu limites, alarme e manutenção ao que eram:
  1. O texto que o SDK antigo escrevia para `0.1 + 0.2` e `0.0005`, `0.30000000000000004` e `5.0E-4`: `400 Alarm limit is not a number`.
  2. Expoente ou 16º dígito (`21.11111111111111`, `0.30000000000000004`, `5.0E-4`, `5e-4`, `-1.5E1`, `1234567890123456`), no par `temp` e em `tmin`: `400` nos 12 pedidos, limites intactos.
  3. 15 dígitos (`21.1111111111111`), o mesmo entre aspas, `0.0005` e `-15`: `200`, lidos de volta como o `float` (`21.11`, `21.11`, `0.00`, `-15.00`).
  4. `updateAlarms` com `0.1 + 0.2`, `190.0 / 9` e `0.0005`: o SDK escreveu `temp [0.3,21.11111]` e `hum [0.0005,50.0]`; a placa respondeu `200` e devolveu `[0.30,21.11]` e `[0.00,50.00]`.
  5. Mínima igual à máxima em `float` (`[5,5.0000001]`) e trocada (`[30,20]`): `200`, nada em `rejected`, e a máxima reescrita: `[5.00,5.10]` e `[30.00,30.10]`.
  6. `slots[].lim` com `5.0E-4`: `200` com `rejected: ["slots.lim"]`, nada em `applied`, sem reboot, limites intactos. Foi um commit de verdade: a placa recusa ensaio com a seção `slots`.
  7. `maint` de `6.0E1`: `200`, nada em `rejected` e nenhuma janela aberta; o controle, `maint` de `60`, abriu 60 s.
  8. Faixas, com `400 Alarm limit outside channel range` do lado de fora: `temp` aceita −327,68 e 327,66 e recusa −327,69 e 327,67; `hum` aceita 0 e 102,3 e recusa −0,01 e 102,4; `press` aceita 0 e 1638,3 e recusa −0,01 e 1638,4; `lux` aceita 0 e 167772,15 (devolvido como 167772,16, o `float` dele) e recusa −0,01 e 167772,2. Bate com a tabela do [`MANUAL.md`](MANUAL.md#faixas-aceitas-pelo-firmware).
  9. Leitura: `/api/sensors` devolveu `{"temp":[21.11,30.00],"hum":[0.00,50.00],…}`, com duas casas, e `/api/alarms`, `"tmin":21.1,"tmax":30.0,"hmin":0.0,"hmax":50.0`, com uma.
- **Prova do teste:** contra o simulador passaram os checks 1 a 4, 6 e 7; o 5, o 8 e o 9 reprovaram onde ele difere da placa, como o [`simulator/README.md`](../simulator/README.md) registra (compara e guarda em `double`, devolve 167772,15, imprime o JSON com espaços e todos os dígitos). Foi o simulador que mostrou dois erros da primeira versão do teste, corrigidos antes da placa: o check 6 ensaiava antes do commit, e a placa recusa ensaio com `slots`; o 9 mantinha uma sessão crua aberta, e um segundo login da mesma conta encerra a anterior (`allocSessionSlot`).

## Medições na bancada física (2026-12-09, Pico W, depois da revisão)

- **Placa:** Raspberry Pi Pico W (RP2040), serial `E6642815E34C1824`, firmware `3.0.4-pro` (`env=release`), nome `SIM0025`, `pinPolicy=(min=4, max=8, kb=3, alpha=0)`. A outra Pico da bancada (`E660C062131E3E27`) não foi tocada: todo comando do `picotool` levou `--ser`.
- **Backup e restauração da flash (2.097.152 B):**
  - BOOTSEL pelo toque de 1200 baud na porta CDC da própria placa (esta imagem não expõe a interface de reset que o `picotool -f` usa).
  - Duas leituras iniciais idênticas (`picotool save -a --ser E6642815E34C1824`): SHA-256 `8fb4b32c6c544c1f1d8cc36c39440c16b596409fe0ff41fec273286e211a8bc0`.
  - Restauração ao final (`picotool load flash-read1.bin -t bin -o 0x10000000 --ser …`) + releitura (`picotool save -a`) + `cmp`: **idêntica byte a byte** ao backup (mesmo SHA-256). A placa voltou em HTTP em 15,7 s, com o nome `SIM0025` e sem HTTPS; nenhum login foi tentado nela depois disso. A outra Pico manteve o número de dispositivo USB da sessão inteira (não foi reiniciada). A porta CDC da Pico W mudou de nome entre reboots (`ttyACM1` → `ttyACM2`), e a restauração a localizou pelo serial do udev, não pelo nome.
- **Suíte do SDK na placa (`SimutBenchVerificationTest`), por HTTP:** passos 1 a 6b e registry aprovados: troca forçada do admin, conta `server` (`perms=7945`), ciclo de usuários com senha Latin-1, relogin automático depois do `403`, limites e manutenção ao vivo no slot 0, `sensor_scan` com 5 sondas, `renameSensorsLive` no DS18B20 do slot 0 e `renameSensors` com reboot real no slot 1. Como cada resposta passa pelo parse estrito da revisão, a suíte também prova esse parse contra respostas reais.
- **Premissas e correções da revisão (`SimutBenchReviewTest`), por HTTP:**
  1. `]` no nome: a placa apaga a conta no `del` e descarta o `add` sem `rejected`, e o `_dry=1` também não vê; o SDK recusa o nome antes de enviar.
  2. `maint` acima de 30 dias: a placa corta para 30 dias (`MAINT_MAX_SEC`; 2.591.999 s restantes na leitura seguinte), aplica e lista `maint` em `rejected`; o SDK recusa.
  3. Senha temporária: `409` em `/api/status`, `200` em `/api/perms` e `Connection: keep-alive`.
  4. Ensaio com `reboot:true` não derruba a sessão: a chamada seguinte levou 28 ms, contra 822 ms de uma chamada com login.
  5. Keep-alive: (a) `BenchKeepAlive`: a placa fechou a conexão ociosa 5.002 ms depois da resposta; com POSTs espaçados de 4.988 a 5.006 ms, 3 de 20 puros falharam e 20 de 20 pelo SDK responderam, com 4 reenvios contados. Numa execução anterior, a varredura fixa de 4,96 a 5,04 s em passos de 20 ms não pegou a corrida (10 de 10 puros), e é por isso que o teste agora mede o instante primeiro. (b) Com um segundo cliente consultando a placa a cada 40 ms e POSTs a cada 60 ms, 40 de 40 puros e 40 de 40 pelo SDK, sem erro do segundo cliente.
  6. Cliente fechado recusado em 0 ms, sem login novo; `register()` que substitui o cliente no meio de uma coleta faz a coleta seguinte buscar a placa de novo.
- **HTTPS (`SimutBenchHttpsTest`):** par EC P-256 autoassinado (SAN `IP:192.168.3.24`, só no scratchpad da sessão) instalado por `POST /api/tls` com `tools/install_tls_cert.py` do [`simut`](https://github.com/angeloINTJ/simut); a placa voltou servindo TLS em 18,8 s e o HTTP simples deixou de responder.
  - O trust store padrão do JDK recusa o certificado (prova de que o TLS está ligado); o teste confia só nesse certificado, sem "trust all".
  - O cookie de sessão sai com `Secure` (o firmware sabe que serve HTTPS, condição do ramo que recebe a senha em texto puro).
  - Senha com U+20AC: a placa responde `400` por HTTPS; o SDK recusa antes de enviar.
  - Troca forçada para `senhã123` e login com ela; o digest SHA-256 dos bytes UTF-8 da mesma senha leva `401`, então o que bateu foi a codificação Latin-1.
  - Troca voluntária entre duas senhas Latin-1 (`senhã123` → `çãoéü456x`) e login com a nova.
  - Keep-alive por TLS (`BenchKeepAlive`): a placa fechou a conexão ociosa 5.044 ms depois da resposta; com POSTs espaçados de 5.030 a 5.048 ms, 5 de 20 puros falharam e 20 de 20 pelo SDK responderam, com 5 reenvios contados.
  - Mutantes do SDK, cada um pego no passo esperado: sempre mandar o hash na troca forçada (passo 4, `401`), sempre mandar o hash na troca voluntária (passo 6, `401`) e codificar o formulário em ISO-8859-1 (passo 4, `400 Weak password`), esses três contra uma revisão anterior do teste (antes da espera pelo fim do bloqueio e do passo 7 medido; os passos 4 e 6 não mudaram); e nunca reenviar (passo 7: 6 de 20 chamadas do SDK falharam, com 0 reenvios, enquanto 4 de 20 puras falhavam).
- **`503 NTP not synced` (`SimutBenchNtpTest`):** com o DNS da placa apontado para `192.0.2.1`/`192.0.2.2` (o firmware tenta também `time.nist.gov` e `pool.ntp.org`, então trocar só `ntp_server` não basta), `/api/status` disse `ntp 0` de 95 s a 154 s de uptime (antes, `ntp 1`). `renameSensorsLive` saiu em 24 ms como `SimutApiException(503)`, com 4 retentativas configuradas; a resposta crua da placa não traz `Retry-After`. O mutante que trata todo `503` como ocupado foi pego (`SimutBusyException` depois das retentativas).
- **`503 Display in use` com o painel tocado (`SimutBenchTouchTest`), por HTTP, numa segunda sessão da mesma tarde:** backup novo antes (duas leituras idênticas, SHA-256 `b33375b668bcac9b670a3a96f3cfa057f295ec5f082bafb3c56c4c7e2dd3d076`; difere do primeiro porque a placa gravou logs e histórico desde a restauração) e restauração conferida byte a byte depois. O toque vem de `POST /api/touch` (rota de bancada do firmware, `PERM_SYS_CONFIG`), no cartão de cima do painel. Acionar o IRQ do XPT2046 (GP20) pela picohand não serviria: nenhuma linha dela chega ao GP20 (as dela vão ao RUN, ao BOOTSEL, ao GP16 e ao GP17, o chip-select do touch), e uma amostra sem pressão é descartada (`DisplayManager_Touch.cpp`), então nenhum toque seria aceito.
  - Premissa: o toque fez o `commit_all` em ensaio responder `503 Display in use` com `Retry-After: 5` em 47 ms, e 200 de novo 5.051 ms depois do toque.
  - Com 3 retentativas, o SDK recebeu 503, esperou e a tentativa seguinte deu 200 aos 5.051 ms (respostas `[503, 200]`). Sem retentativas, `SimutBusyException(retryAfter=5)` em 20 ms. Com um toque a cada 3 s e 2 retentativas, o SDK desistiu aos 10.086 ms com `SimutBusyException(retryAfter=5)` (respostas `[503, 503, 503]`).
  - Mutantes pegos no passo 2: nunca repetir o 503 ocupado (`SimutBusyException`) e ignorar o `Retry-After` com espera fixa de 3 s (respostas `[503, 503, 200]`).
  - A espera de 5 s do `Retry-After` cai dentro da janela em que a placa fecha a conexão ociosa (5 s): nas duas execuções do SDK real a repetição achou a conexão fechada e foi reenviada (1 reenvio cada); nas duas do mutante sem reenvio a corrida não aconteceu e ele passou. Este teste, portanto, não prova o reenvio; quem prova é o `BenchKeepAlive`.
- **Paridade OpenAPI com respostas reais (`tools/bench_openapi_parity.py`), por HTTPS:** 12 de 12 respostas conferem com [`openapi/simut-api.yaml`](../openapi/simut-api.yaml): `login_init`, `login`, `perms`, `sec_status`, `users`, `status`, `config`, `sensors`, `alarms`, `commit_all` em ensaio, o `503` de `/api/calib` com `ntp 0` e o `204` do `logout`. Antes, a mesma ferramenta passou 11 de 11 contra o simulador (prova do instrumento). Dois mutantes do contrato deram exatamente um achado cada: `bogus` exigido em `sys` de `/api/status` e o `503` de `/api/calib` fora do contrato.
- **Fronteira de ociosidade do keep-alive por TLS (sonda no scratchpad, antes do teste versionado):** a placa fecha a conexão ociosa com EOF limpo 5.045 a 5.046 ms depois da resposta (4 medições). Com POSTs de 4,90 a 5,10 s em passos de 20 ms, 22 de 22 puros e 22 de 22 pelo SDK passaram; de 5,030 a 5,060 s em passos de 2 ms, 4 de 32 puros falharam, todos com `HTTP/1.1 header parser received no bytes`, e 32 de 32 pelo SDK passaram. Um cliente Python (`requests`) que reusou a conexão depois de 5 s levou `Connection reset by peer`, assinatura que o SDK não reenvia; o JDK não a mostrou em nenhuma das 54 tentativas puras da sonda (22 + 32).

### Depois da bancada: ajustes da revisão de contexto limpo

A revisão das mudanças desta bancada (feita com a placa já restaurada) pediu ajustes que não passaram pela placa. Eles rodaram contra o simulador e contra servidores falsos locais:

- **Testes que passavam sem provar:** com o reenvio não exercitado, o passo 7 do HTTPS e os passos 5a e 5b da revisão diziam `OK`. Agora dizem `NOT EXERCISED` e o resumo final lista o passo; o 5b passou a contar os reenvios. Contra o simulador, o `BenchKeepAlive` final mediu o fechamento ocioso em 5.000 ms, a corrida não aconteceu em 20 tentativas puras e o relatório saiu `NOT EXERCISED`, como deve.
- **`BenchKeepAlive`:** recusa placa que não fecha a conexão ociosa em 30 s (antes media "30.000 ms" e varria em volta disso) ou que fecha em menos de 100 ms, e só conta como corrida a falha com a assinatura `header parser received no bytes`; outro erro de E/S para a bancada.
- **`SimutBenchReviewTest`:** a janela de manutenção volta a 0 num `finally` (uma falha no meio deixava os alarmes do sensor calados por 30 dias), e o Javadoc diz o que o teste muda na placa.
- **`tools/bench_openapi_parity.py`:** resposta cortada ou ilegível sai com código 2, e não 1 (servidor falso com `Content-Length` maior que o corpo: 1 antes, 2 depois); erro de schema cita a regra e o valor esperado, sem ecoar o valor recebido; senha fora de Latin-1 para antes de qualquer pedido sem citar o caractere (antes saía `'\u20ac' in position 4`); com `ntp 0`, um `429` de `/api/calib` é esperado como a placa pede e a sonda exige o `503`. No simulador com o relógio desligado, a segunda execução seguida recebeu `429`, esperou e conferiu o `503` (13 de 13 respostas).

### Como repetir esta bancada

Nada disto roda no CI: precisa de uma placa e altera a configuração dela. Guarde as senhas em arquivos `0600` fora do repositório e passe-as por variável de ambiente; nenhum dos testes as imprime. Enquanto uma suíte roda, não abra outra sessão da conta que ela usa: a placa mantém uma sessão por conta, e a nova encerra a anterior.

1. **Backup:** BOOTSEL (toque de 1200 baud na porta CDC ou botão), `picotool save -a --ser <serial> leitura1.bin` duas vezes, `cmp` entre as leituras, `picotool reboot --ser <serial>`. Para testar outra versão do firmware, grave a imagem dela ainda em BOOTSEL, com `picotool load <firmware.uf2> --ser <serial>` e `picotool reboot --ser <serial>`: a gravação pela USB mantém o sistema de arquivos, então a primeira partida migra os dados como num aparelho em campo.
2. **Compilar:** `bash java/build_and_test.sh` deixa o JAR e as classes de teste em `java/target/`; os testes abaixo rodam com `java -cp java/target/simut-sdk-0.1.0.jar:java/target/test-classes io.github.angelointj.simut.<Classe>`.
3. **`SimutBenchVerificationTest`** (cria a conta `server` na v3.0.4-pro; na v3.1.0-pro, dá `CALIB` à `server` do aparelho e faz o reset dela): `system admin reset confirm` no console serial imprime a senha temporária do admin uma vez; rode com `SIMUT_BENCH_URL`, `SIMUT_BENCH_UID`, `SIMUT_BENCH_ADMIN_OTP` (essa senha), `SIMUT_BENCH_NEW_ADMIN_PASS` e `SIMUT_BENCH_SERVER_PASS`.
4. **`SimutBenchReviewTest`:** `SIMUT_BENCH_URL`, `SIMUT_BENCH_UID`, `SIMUT_BENCH_SERVER_PASS` e `SIMUT_BENCH_ADMIN_PASS` (a nova senha do admin).
5. **HTTPS** (imagem com `SIMUT_WEB_HTTPS`, hoje `pico_w_release`): gere o par com `openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -subj /CN=simut-bench -addext subjectAltName=IP:<ip>`, instale com `tools/install_tls_cert.py --reboot` do [`simut`](https://github.com/angeloINTJ/simut) e rode **`SimutBenchHttpsTest`** com `SIMUT_BENCH_HTTPS_URL`, `SIMUT_BENCH_CERT`, `SIMUT_BENCH_ADMIN_PASS` e `SIMUT_BENCH_SERVER_PASS`. Para desfazer: `system https off confirm` no console serial.
6. **NTP:** `commit_all` com `{"net":{"dns_auto":0,"dns1":"192.0.2.1","dns2":"192.0.2.2"}}` (reinicia), espere `/api/status` dizer `ntp 0` por um minuto e rode **`SimutBenchNtpTest`** (`SIMUT_BENCH_URL`, `SIMUT_BENCH_SERVER_PASS` e, em HTTPS, `SIMUT_BENCH_CERT`).
7. **Toque:** **`SimutBenchTouchTest`** (imagem com display TFT) com `SIMUT_BENCH_URL`, `SIMUT_BENCH_ADMIN_PASS` (toca pela `/api/touch`), `SIMUT_BENCH_SERVER_PASS` e, em HTTPS, `SIMUT_BENCH_CERT`; todo commit é ensaio.
8. **Paridade:** `SIMUT_BENCH_PASS="$(cat <arquivo com a senha do admin>)" python3 tools/bench_openapi_parity.py --url <url> [--cafile <cert>]` (a senha não vai para o histórico do shell); com `ntp 0` ela inclui o `503` de `/api/calib`.
9. **Limites de alarme:** `system admin reset confirm` no console serial (a senha temporária sai numa linha só dela: grave a saída num arquivo `0600` e não a exiba) e **`SimutBenchAlarmLimitTest`** com `SIMUT_BENCH_URL`, `SIMUT_BENCH_ADMIN_OTP` (essa senha) e `SIMUT_BENCH_ADMIN_PASS` (a nova, que o teste define); sem `SIMUT_BENCH_ADMIN_OTP`, ele entra direto com `SIMUT_BENCH_ADMIN_PASS`. Muda limites, alarme e manutenção do primeiro slot ativo e os devolve ao fim.
10. **Exemplo Tomcat contra a placa:** suba o exemplo como no [README dele](../examples/tomcat11-postgresql/README.md), com o conector do Tomcat num endereço que a placa alcança, `SIMUT_SERVICE_USER=server` e a senha dessa conta, e cadastre a placa em `simut_devices` (uid, IP e porta). Aponte a telemetria para ele com `commit_all` `{"sys":{"t_srv":"<IP do host>","t_port":<porta>,"t_path":"/simut/webhook/simut","a_path":""}}` (a 2ª linha precisa de `a_en` ligado) e force o envio com `POST /api/action?op=tel_sync`. Confira as leituras e o CRC no banco, mude um limite por `PUT /simut/api/devices/<uid>/sensors/<slot>/alarms` e espere-o voltar pelo webhook. Para a 2ª linha, abra e feche uma janela de manutenção (`{"alarms":{"sensors":[{"idx":<slot>,"maint":300}]}}` e depois `"maint":0`) e confira `maint_on` e `maint_off` em `simut_alarm_events`; uma mudança de limite pela API não posta `alarm_lim`. O log de acesso do Tomcat guarda as linhas num buffer: espere por elas ou leia-o depois de parar o Tomcat.
11. **Restaurar:** BOOTSEL (ache a porta CDC pelo serial, com `udevadm info -q property -n /dev/ttyACMx`: o nome muda entre reboots), `picotool load leitura1.bin -t bin -o 0x10000000 --ser <serial>`, releitura com `picotool save -a` e `cmp` contra o backup, `picotool reboot --ser <serial>`.

## Medições na bancada física (2026-12-08)

- **Placa:** Raspberry Pi Pico 2 W (RP2350), serial `6A73539D612923CA`, firmware `3.0.4-pro` (`env=releasetwo`), `pinPolicy=(min=4, max=8, kb=3, alpha=0)`.
- **Backup e restauração da flash (4.194.304 B):**
  - Duas leituras iniciais idênticas (`picotool save -a`): SHA-256 `b4b7a1a085edfce792ae727de96ba8f67839b316879320caa537937ee8e1bb9e`.
  - Restauração integral ao final (`picotool load --ignore-partitions ... -o 0x10000000`) + releitura (`picotool save -a`) + `cmp -s`: **idêntica byte a byte** ao backup inicial.
- **Suíte Java SDK na placa (`SimutBenchVerificationTest`):**
  - Reset de `admin` pela serial USB (`system admin reset confirm`), login com OTP, validação de `409` antes da troca obrigatória e conclusão via `/api/force_chpass`.
  - Criação da conta `"server"` (`perms=7945` / `SERVICE_ACCOUNT_WITH_CALIB`) e conclusão da troca obrigatória.
  - Ciclo completo de usuários (`sdkop`/`sdkop2`, PIN válido, rejeição de PIN duplicado mantendo `creds`, troca voluntária com senha Latin-1 `senhã123`, `clearUserPin`, `setUserPin`, `resetUserPassword`, `updateUserPermissions`, `deleteUser`).
  - Recuperação automática de `/api/sensors` após revogação externa de sessão (`403` → checagem `/api/perms` → relogin).
  - Limites de alarme e janela de manutenção (`120 s`) aplicados ao vivo no slot `0` + restauração; `sensor_scan` detectou `5` sondas.
  - **Descoberta de hardware validada:** sondas **DS18B20 pareadas** (ROM não-zero) recarregam o `friendlyName` do `/calib.csv` no boot; o método `renameSensorsLive` (`POST /api/calib`, `PERM_CALIB`) renomeou o slot `0` ao vivo (sem reboot) e sobreviveu ao reboot seguinte causado por `renameSensors` no slot `2` (sem ROM), que reiniciou (`reboot_for: ["slots"]`) e restaurou o nome original em seguida.
  - `SimutClientRegistry` inicializado e encerrado com sucesso.
- **Paridade OpenAPI 3.1 contra respostas reais da placa:**
  - `GET /api/login_init` (com `name` e `serial`), `POST /api/login`, `GET /api/perms`, `GET /api/status`, `GET /api/config`, `GET /api/sensors`, `GET /api/alarms`, `GET /api/users` (`3` contas) e `GET /logout` (`HTTP 204`) validados sem erros contra [`openapi/simut-api.yaml`](../openapi/simut-api.yaml).

## Medições no simulador / host (2026-12-08, antes da revisão)

| Item | Medição / Resultado | Comando |
|---|---|---|
| Contrato OpenAPI 3.1 | `16` operações, `42` schemas, `16` casos positivos e `5` negativos (`OK`) | `python3 openapi/validate_openapi.py` |
| Mutantes OpenAPI | `5/5` mutantes rejeitados | `python3 tools/check_openapi_mutants.py` |
| Suíte do simulador | `5` testes `OK`, zero `ResourceWarning` | `python3 -m unittest discover -s simulator -v` |
| SDK Java (`--release 17 -Xlint:all -Werror`) | Compilação limpa; `simut-sdk-0.1.0.jar` = `42.841 B` | `bash java/build_and_test.sh` |
| Suíte unitária + fuzz Java | `SimutUnitAndFuzzTest` (`250` casos fuzz + vetores) aprovado | `bash java/build_and_test.sh` |
| Suíte de integração Java × Simulador | `SimutSdkIntegrationTest` aprovado | `bash java/build_and_test.sh` |
| Paridade SHA-256 Python ↔ Java | Vetores ASCII + Latin-1 (`senhã123`) idênticos; rejeição `> U+00FF` confirmada | `python3 tools/check_sha256_parity.py` |
| Varredura de segredos + índice de docs | `0` segredos, mutantes `--selftest` aprovados, links válidos | `python3 tools/scan_secrets.py --selftest && python3 tools/check_docs_index.py --selftest` |
