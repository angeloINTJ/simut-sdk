# Verificação (`VERIFICATION.md`)

**Classificação:** Living · **Última atualização:** 2026-12-10

Este documento registra apenas o que foi **efetivamente executado e medido**, separando explicitamente o que rodou no **simulador local** do que rodou em **hardware físico SIMUT**.

Os commits citados aqui são do histórico anterior a 2026-12-10, que citava o firmware fechado e ficou guardado pelo mantenedor, fora do repositório público. O histórico público recomeça num commit só, com os mesmos arquivos do último commit daquele histórico.

## Status geral (2026-12-09)

| Ambiente | Estado | Observação |
|---|---|---|
| **Pipeline local (`python3 tools/ci_local.py`)** | **APROVADO** | 10/10 portões verdes com o JDK 21.0.13.1 primeiro no `PATH`, como o runner passou a exigir, num worktree limpo de cada um dos dois últimos commits do ramo `fix/target-environment`, em 2026-12-10: `555b1ef`, a remoção das referências ao firmware fechado, em 175 s, e `e313f93`, o registro da bancada com o código final, em 176 s. Antes, `a6a99b8` (com o exemplo Tomcat) tinha passado em 174 s. O teste `s16` do laboratório (parada pelo caminho com link simbólico) falhou uma vez em quatro execuções da suíte, com os scripts inalterados, e passou nas outras três |
| **Bancada física (Pico W `E6642815E34C1824`)** | **APROVADO em 2026-12-09** | Firmware `3.0.4-pro` (`release`) em `192.168.3.24:8080`: a revisão por HTTP e por HTTPS ([detalhes](#medições-na-bancada-física-2026-12-09-pico-w-depois-da-revisão)) e, depois, os limites de alarme por HTTP, 9 de 9 ([detalhes](#medições-na-bancada-física-2026-12-09-pico-w-limites-de-alarme)); por fim, com o código final (o de `a6a99b8`), as suítes de verificação, revisão, limites e paridade e o exemplo Tomcat contra a placa, 12 de 12 ([detalhes](#medições-na-bancada-física-2026-12-09-pico-w-código-final-e-exemplo-tomcat)); flash restaurada byte a byte ao fim de cada sessão |
| **Bancada física (Pico 2 W `6A73539D612923CA`)** | APROVADO em 2026-12-08, antes da revisão | Firmware `3.0.4-pro` (`releasetwo`) em `http://192.168.3.33:8080`, flash restaurada byte a byte |
| **Exemplo Tomcat 11 + PostgreSQL** | **APROVADO em 2026-12-09** | `run_e2e.py`: 105/105 checagens no Tomcat 11.0.30 com JDK 21.0.13.1, PostgreSQL 16.16 e 18.7 e o simulador como aparelho, com três ciclos de undeploy e redeploy em cada ([detalhes](#exemplo-tomcat-11--postgresql-2026-12-09-host-e-simulador)); contra a Pico W, 12 de 12 ([detalhes](#medições-na-bancada-física-2026-12-09-pico-w-código-final-e-exemplo-tomcat)) |
| **Build Maven** | **APROVADO** | Maven 3.9.16 com o JDK 21.0.13.1 do ambiente suportado (2026-12-09, offline, 3 s) e com o JDK 17.0.21.1 (`de7712d`), cada um apontado por `JAVA_HOME`; o `pom.xml` usa as flags do CI |
| **shellcheck** | **APROVADO** | 0.11.0, 0 achados em `java/build_and_test.sh`, `lab/start_lab.sh` e `lab/stop_lab.sh` (de novo em `de7712d`) |
| **Imagem Docker do simulador** | **APROVADO antes da revisão do ramo** | Docker 29.1.3 e Compose 2.40.3: os dois contêineres rodam como `simut` (uid 10001), publicam só em `127.0.0.1` e recusam conexão pelo IP de rede; SDK e contrato conferem contra eles. Depois disso o `simut_sim.py` mudou e o `Dockerfile` não; a imagem não foi refeita |

### O que ainda não rodou

- **O exemplo Tomcat 11 + PostgreSQL no pacote `tomcat11` do Ubuntu:** os dois arneses usam o tarball da Apache ([detalhes](#exemplo-tomcat-11--postgresql-2026-12-09-host-e-simulador)). Os comandos do console do aparelho que o README cita também não rodaram: contra a placa, o arnês a configurou pela API ([detalhes](#medições-na-bancada-física-2026-12-09-pico-w-código-final-e-exemplo-tomcat)).
- **As correções da terceira revisão (2026-12-09), uma a uma, na placa:** cada uma foi provada contra o simulador, aparelhos falsos e o código-fonte do firmware ([detalhes](#terceira-revisão-2026-12-09-host-e-simulador)); na placa, só as suítes de bancada rodaram com o código final, e passaram ([detalhes](#medições-na-bancada-física-2026-12-09-pico-w-código-final-e-exemplo-tomcat)).
- **As correções da segunda revisão, da revisão do ramo e dos achados dessas correções (2026-12-09), uma a uma, na placa, fora os limites de alarme:** cada uma foi provada contra o simulador, aparelhos falsos e o código-fonte do firmware ([detalhes](#segunda-revisão-2026-12-09-host-e-simulador)); na placa, só as suítes de bancada rodaram com o código final, e passaram ([detalhes](#medições-na-bancada-física-2026-12-09-pico-w-código-final-e-exemplo-tomcat)). Os limites de alarme (o formato que o `updateAlarms` escreve, a recusa do expoente e do 16º dígito, a reescrita da máxima, as faixas dos canais e as casas da leitura) foram medidos na placa depois ([detalhes](#medições-na-bancada-física-2026-12-09-pico-w-limites-de-alarme)).
- **Queda de 30 ms com outro cliente esperando** (`REVIEW 5b`): em duas execuções, 40 de 40 POSTs puros e 40 de 40 pelo SDK passaram, sem erro do segundo cliente. Sem a corrida, o reenvio nesse caminho segue provado só no servidor de teste; a queda por ociosidade (5 s), essa sim, foi reproduzida na placa.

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

1. **Backup:** BOOTSEL (toque de 1200 baud na porta CDC ou botão), `picotool save -a --ser <serial> leitura1.bin` duas vezes, `cmp` entre as leituras, `picotool reboot --ser <serial>`.
2. **Compilar:** `bash java/build_and_test.sh` deixa o JAR e as classes de teste em `java/target/`; os testes abaixo rodam com `java -cp java/target/simut-sdk-0.1.0.jar:java/target/test-classes io.github.angelointj.simut.<Classe>`.
3. **`SimutBenchVerificationTest`** (cria a conta `server`): `system admin reset confirm` no console serial imprime a senha temporária do admin uma vez; rode com `SIMUT_BENCH_URL`, `SIMUT_BENCH_UID`, `SIMUT_BENCH_ADMIN_OTP` (essa senha), `SIMUT_BENCH_NEW_ADMIN_PASS` e `SIMUT_BENCH_SERVER_PASS`.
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
