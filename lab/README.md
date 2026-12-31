# Laboratório local interativo do `simut-sdk`

Este laboratório sobe um ambiente completo no seu PC para você ver, na prática, como um backend Java usa o **`simut-sdk-0.4.1.jar`** para conversar com aparelhos SIMUT e manter um banco sincronizado, **sem Tomcat, PostgreSQL, Docker nem placa física**.

## Como iniciar, usar e parar

1. **Subir o ambiente.** Precisa do JAR do SDK em `java/target/simut-sdk-0.4.1.jar`. O script o gera se não existir e o gera de novo se alguma fonte de `java/src/main/java` for mais nova que ele (um JAR velho rodaria um SDK que já não é o do repositório). Compila em `LAB_BUILD_DIR/sdk-classes` e troca o JAR por rename, sem tocar em `java/target/classes`. O `java/build_and_test.sh` troca o dele do mesmo jeito (grava ao lado e faz `mv`), então um start que rode durante o build nunca lê o JAR faltando ou pela metade. Um JAR escolhido por você com `SIMUT_SDK_JAR` nunca é gerado nem trocado:
   ```bash
   bash lab/start_lab.sh
   ```
   O script só escreve "pronto" quando os três serviços respondem com a identidade esperada. Se uma porta estiver ocupada ou um processo morrer na subida, ele para, derruba o que já tinha iniciado e diz o motivo. A sonda de prontidão fala direto com `127.0.0.1`: um `http_proxy` ou `HTTP_PROXY` no ambiente não a desvia. Um `flock` em `LAB_BUILD_DIR/.lab.lock` impede dois `start_lab.sh` (ou um start e um stop) de mexerem no mesmo laboratório ao mesmo tempo: o segundo sai na hora, com erro, sem iniciar nem encerrar nada.
2. **Abrir o painel no navegador:** `http://127.0.0.1:8090`
3. **Encerrar tudo** (o backend para o HTTP e faz logout limpo nas placas simuladas):
   ```bash
   bash lab/stop_lab.sh
   ```
   O `start_lab.sh` grava em cada `.pid` o registro `PID:STARTTIME:PORTA` (o starttime é o campo 22 de `/proc/<pid>/stat`, o instante em que o processo nasceu). O `stop_lab.sh` só encerra um processo se o PID e o starttime baterem, o dono for o seu usuário e a linha de comando for a do laboratório, argumento por argumento: `java [opções da JVM] -cp ... lab.SimutLabServer` para o servidor (as opções antes do `-cp`, como as que um script que embrulha o `java` acrescenta, são aceitas), `python3 <esta árvore>/simulator/simut_sim.py ... --port <a gravada>` para cada simulador. Um número de PID reaproveitado por outro programa, mesmo um `tail -f simulator/simut_sim.py` ou um simulador iniciado à mão, nasceu em outro instante: é deixado em paz, e o `.pid` velho é apagado com um aviso. Um `.pid` só com o PID (de uma versão antiga dos scripts) não prova nada e também não é obedecido: se houver um laboratório antigo de pé, encerre-o à mão uma vez. Precisa de `/proc` (Linux).

   O `stop_lab.sh` só diz "encerrado" (código 0) se encerrou de verdade: depois de parar o que reconhece, confere que nenhuma das portas gravadas nos `.pid` continua escutando e que nada sobreviveu ao `SIGKILL`. Se sobrou algo, diz o quê e sai com código 1; um processo que ele recusou por não reconhecer aparece pela porta (`ss -ltnp 'sport = :<porta>'` diz quem é). Ele espera um start ou stop em andamento terminar (até `LAB_LOCK_WAIT_SEC`). O stop que o próprio `start_lab.sh` chama (no reinício e na limpeza de uma subida que falhou) herda a trava e não espera por ela, mesmo com `LAB_BUILD_DIR`, ou o repositório, atrás de um link simbólico: a trava é reconhecida pelo arquivo, não pelo texto do caminho.

### Variáveis de ambiente

Todas são opcionais; o `start_lab.sh` repassa as três portas ao Java, então nada fica fixo no código. O script valida e normaliza as três portas: zeros à esquerda (`08090`) valem a mesma porta e são tirados (a espera de prontidão, o `.pid` e a comparação entre as três usam o número), e um valor fora de 1 a 65535, ou com mais de 5 algarismos depois dos zeros, sai com código 2.

| Variável | Padrão | Efeito |
|---|---|---|
| `LAB_PORT` | `8090` | Painel e backend (só escutam em `127.0.0.1`) |
| `SIM1_PORT` | `18081` | Simulador 1, "Câmara Fria 01" |
| `SIM2_PORT` | `18082` | Simulador 2, "Sala Vacinas 02" |
| `SIMUT_SDK_JAR` | `java/target/simut-sdk-0.4.1.jar` | JAR do SDK a usar. Só o JAR padrão é gerado (e regenerado, quando uma fonte é mais nova). Se apontar para outro caminho e ele não existir, o script falha em vez de gerar um |
| `LAB_LOCK_WAIT_SEC` | `120` | Só do `stop_lab.sh`: quantos segundos esperar um start ou stop em andamento terminar antes de desistir com erro. O `start_lab.sh` não espera: sai na hora |
| `LAB_BUILD_DIR` | `lab/build` | Classes compiladas, logs, arquivos `.pid` e `db_state.json` |
| `SIMUT_SERVICE_USER` | `servidor` | Conta com que o backend entra nos aparelhos. É a conta "do laboratório": o painel a marca, e o backend recusa resetar a senha ou excluir essa conta (`409`). O overview informa o nome em `labServiceUser` |
| `SIMUT_SERVICE_PASSWORD` | `servidor1234` | Senha dessa conta no aparelho. Com ela errada, o aparelho recusa o login (`401`) e o painel manda conferir esta variável |

`SIMUT_SERVICE_USER` e `SIMUT_SERVICE_PASSWORD` só o servidor Java lê; o `start_lab.sh` não as muda, então basta exportá-las antes de rodá-lo. Os valores padrão são as contas iniciais do simulador (veja [`simulator/README.md`](../simulator/README.md)), não segredos; num aparelho real, use a sua própria conta de serviço. Por exemplo, para o laboratório entrar como `admin`:

```bash
SIMUT_SERVICE_USER=admin SIMUT_SERVICE_PASSWORD=admin1234 bash lab/start_lab.sh
```

Exemplo, em portas livres e sem tocar em `lab/build`, a partir de qualquer pasta:

```bash
LAB_PORT=8191 SIM1_PORT=18191 SIM2_PORT=18192 LAB_BUILD_DIR=/tmp/meu-lab \
  SIMUT_SDK_JAR=/caminho/simut-sdk.jar bash /caminho/do/repo/lab/start_lab.sh
LAB_BUILD_DIR=/tmp/meu-lab bash /caminho/do/repo/lab/stop_lab.sh
```

## O que está rodando e como isso equivale à produção

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../docs/images/arquitetura-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../docs/images/arquitetura.svg">
  <img src="../docs/images/arquitetura.svg" alt="Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho." width="832">
</picture>

A produção de ponta a ponta, que a tabela compara com o laboratório: o front, o backend no Tomcat, os aparelhos e o PostgreSQL. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

| No laboratório (`lab/`) | Na produção real | Papel |
|---|---|---|
| [`SimutLabServer.java`](src/lab/SimutLabServer.java) (porta `8090`) | **Tomcat 11 + Java 21** (com `SimutClientRegistry` no `ServletContextListener`) | Backend que recebe os cliques do painel, serializa as chamadas por placa e recebe webhooks |
| [`java/target/simut-sdk-0.4.1.jar`](../java/README.md) | O mesmo `.jar` em `WEB-INF/lib` ou via Maven | Biblioteca que gerencia login SHA-256, token `Bearer`, retry de `503` e `X-SIMUT-Cfg` |
| `lab/build/db_state.json` | **PostgreSQL** (`simut_devices`, `simut_sensors`, `simut_users`) | Banco onde o servidor guarda o último snapshot sincronizado de cada aparelho e os últimos webhooks |
| [`web/index.html`](web/index.html) | **Frontend React / TypeScript** | Painel do operador no navegador (nunca fala direto com o SIMUT) |
| 2x [`simulator/simut_sim.py`](../simulator/README.md) (`18081` e `18082`) | **Placas SIMUT físicas** na rede | Microcontroladores com sensores, tela TFT, limite de 3 sessões e webhooks |

## Experimentos recomendados na tela

O painel tem quatro blocos de contexto (navegador, backend Java e `simut-sdk`, banco local, placa ativa) e três abas. O quadro **Nos bastidores (trace log)** mostra, a cada ação, o que o SDK fez.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../docs/images/chamada-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../docs/images/chamada.svg">
  <img src="../docs/images/chamada.svg" alt="Fluxograma do caminho de uma chamada do SimutClient: a chamada pega a trava do aparelho, faz o login se não há sessão, envia o pedido com prazo e teto de tamanho, refaz o login e reenvia uma vez se a sessão é recusada, espera o Retry-After se o aparelho está ocupado, e termina com o resultado ou com SimutPasswordChangeRequiredException, SimutBusyException, SimutApiException ou SimutException." width="832">
</picture>

O caminho que o `SimutClient` percorre no experimento *Testar retry após 503*: o aparelho responde `503` com `Retry-After`, o cliente espera e reenvia. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../docs/images/equalizacao-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="../docs/images/equalizacao.svg">
  <img src="../docs/images/equalizacao.svg" alt="Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação." width="832">
</picture>

O que o experimento *Simular edição na tela física* percorre: o webhook com o `X-SIMUT-Cfg`, a releitura pelo SDK e o estado gravado. A figura mostra o exemplo Tomcat, e o webhook do laboratório difere dele: só existe `/webhook/simut`; recusa só o pedido com `Origin`, sem `X-SIMUT-Uid`, com uid desconhecido, com JSON inválido ou com corpo acima do limite que vale para qualquer rota do laboratório; responde `{ok, uid, incomingCfg, syncTriggered}`; usa um intervalo de 1 s entre duas releituras do mesmo aparelho; e grava o estado em `lab/build/db_state.json`, no lugar do PostgreSQL. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

1. **Aba Sensores, alarmes e manutenção.** Use *Renomear sensor* (`renameSensorsLive`), *Salvar limites* e *Iniciar manutenção de 5 min* / *Encerrar manutenção* e acompanhe o trace log. O backend recusa com `400`, dizendo o que corrigir, um pedido de alarmes que não mudaria nada ou mudaria errado: corpo vazio, chave desconhecida (a caixa conta: `tempmin` não é `tempMin`), `tempMin` sem `tempMax` (ou o contrário), `tempMin` maior ou igual a `tempMax`, `tempMin` ou `tempMax` que não seja número JSON escrito sem aspas (o painel envia número; o texto `"0x1p2"` valia 4 e `"1d"` valia 1, pela sintaxe de literal do Java), `active` que não seja `true` ou `false` (`1` e `"yes"` desligavam o alarme), `maintSeconds` fora de 0 a 2592000, slot fora de 0 a 15 ou sem sensor ativo. O slot (e o id de usuário) da URL só vale escrito com dígitos ASCII: `%2B0`, `-0` e o zero arábico-índico `٠` não são o slot 0. O id do aparelho da URL é decodificado uma vez só: `%2531` é o texto `%31`, não o `1`. Um limite fora da faixa do canal de temperatura (de -327.68 a 327.66 °C, a do firmware) é recusado pelo próprio aparelho: o lab devolve esse `400` em português, com a faixa e o que corrigir, e o trace registra a chamada que o aparelho recusou. A resposta traz `applied`, só com os campos que o pedido mandou aplicar, e o trace diz o mesmo. O simulador aceita uma gravação em `/api/calib` a cada 5 s por IP, como o firmware: renomear duas vezes seguidas faz o SDK esperar o `Retry-After`.
2. **Aba Usuários e PIN do painel.** Crie um usuário com PIN, veja a `temporaryPassword` entregue uma única vez e os selos de permissão. A conta de serviço do laboratório (`servidor`, ou a que `SIMUT_SERVICE_USER` indicar) não pode ser resetada nem excluída: o backend recusa com `409`, porque o laboratório perderia o acesso ao aparelho.
3. **Aba Experimentos guiados e banco, Experimento 1.** *Simular edição na tela física* faz o simulador disparar o webhook com `X-SIMUT-Cfg`, e o SDK atualiza `lab/build/db_state.json` sozinho. A resposta traz `crcChanged`, que só é verdadeiro se o banco chegou ao CRC novo do aparelho dentro da espera. Um segundo clique em menos de 1 s depois do **fim** da equalização anterior é suprimido pelo cooldown do registry, e o trace log diz isso (`registry.setSyncCooldown`). O webhook suprimido é descartado, não reenfileirado: nesse caso a resposta traz `crcChanged=false` e o banco só equaliza no próximo webhook com CRC diferente que chegar depois da janela de 1 s, ou ao clicar em *Sincronizar aparelho*.
4. **Experimento 2.** *Testar retry após 503* toca a tela por 3 s, e o `SimutClient` espera o `Retry-After` (cerca de 5 s) e conclui a operação. A resposta traz `elapsedMs` e `busyObserved`; o trace só afirma que o SDK recebeu um `503` quando o aparelho estava em toque e a chamada de fato esperou. O teste reaplica o estado atual do alarme do slot 0, lido do aparelho antes do toque (sem snapshot ele não presume mais "ligado"); se o slot 0 não tem sensor ativo, a resposta é `409` e nada muda.
5. **Experimento 3.** *Restaurar estado inicial da placa* volta o simulador ao estado de fábrica e ressincroniza o banco.

### Como simular um sensor sem calibração

No laboratório em execução com as portas padrão, selecione o primeiro aparelho. Em outro terminal, execute o comando abaixo e clique em **Sincronizar aparelho**. O slot 1 deve mostrar **Sem calibração** no lugar da leitura. A mudança no cadastro de calibração pode ocorrer sem alterar o CRC da configuração.

```bash
curl -X POST 'http://127.0.0.1:18081/_sim/calib?slot=1&blocked=1'
```

Para restaurar a leitura, repita o comando com `blocked=0` e sincronize novamente. Essa rota só existe no [simulador](../simulator/README.md#calibração-na-v340-pro-e-na-v341-pro) com firmware a partir da v3.4.0-pro.

## Proteções do backend do laboratório

O `SimutLabServer` escuta só em `127.0.0.1` e, como exemplo para produção:

| Defesa | Comportamento |
|---|---|
| DNS rebinding | Recusa `Host` diferente de `127.0.0.1:<porta>` ou `localhost:<porta>` (403) |
| CSRF nas rotas mutáveis | Exige `X-Requested-With` com o valor exato `SimutLab` (outro valor, como `XMLHttpRequest`, é `403`), `Origin` local (quando presente) e, num **POST** com corpo, `Content-Type` exatamente `application/json` (o parâmetro `; charset=utf-8` é aceito; outro charset ou `application/jsonx` não). O `Content-Type` só se confere em POST: um `DELETE` não tem corpo legítimo, o lab nem o lê, e um navegador só envia `DELETE` entre origens depois de um preflight (`OPTIONS`) que o lab responde sem nenhum cabeçalho CORS |
| Tamanho e forma do JSON | Corpo de até 64 KiB (413 acima); no máximo 64 níveis de aninhamento e só números finitos (400); nenhuma resposta traz `NaN` nem `Infinity`. A gramática é a do RFC 8259: `\u` com exatamente 4 dígitos hexadecimais (`\u+041` e `\u-001` são 400), número sem zero à esquerda, sem ponto sem dígitos e só com dígitos ASCII (`007`, `1.` e `-.5` são 400) e nenhum caractere de controle cru dentro de string |
| PIN | Um PIN que a política do aparelho recusa (tamanho ou caracteres) é `400`, com a regra na mensagem (por exemplo, "de 4 a 8 caracteres, somente números (0-9)"), e não `502`. O PIN e o nome (de sensor ou de usuário) só valem como texto JSON: número, booleano ou objeto é `400` dizendo o que o lab recebeu (`{"name":true}` renomeava o sensor para `true`, e um PIN em número perde o zero à esquerda) |
| Conexões e threads | O HTTP roda num pool de no máximo 32 threads, e o `HttpServer` do JDK tem prazos, definidos antes de ele ser criado: 10 s para a linha de requisição e os cabeçalhos chegarem (`sun.net.httpserver.maxReqTime`), 120 s dos cabeçalhos ao fim da resposta, o que inclui ler o corpo (`maxRspTime`), e 30 s de ociosidade entre pedidos (`idleInterval`); um `-D` seu com a mesma propriedade vale. O teto de threads tem um custo: 32 conexões paradas com o pedido pela metade, o tamanho do pool, já deixam o lab sem atender por até cerca de 10 s (o `maxReqTime`), não só uma inundação de centenas. Um pedido que chega nesse intervalo espera até as paradas serem fechadas, e, se a conexão dele também passar do prazo, é fechada sem resposta: o cliente precisa repetir. A medição datada está em [`docs/VERIFICATION.md`](../docs/VERIFICATION.md) |
| Ordem das rotas | Método e rota são conferidos antes da trava do aparelho: um `404` não espera por um `touch-test` (esperava 4,5 s) |
| Webhook `/webhook/simut` | Recusa qualquer requisição com cabeçalho `Origin` (o firmware não o envia; um navegador sempre envia). Exige `X-SIMUT-Uid` de um aparelho conhecido (400 e 404). O registry tem cooldown de 1 s por aparelho (contado a partir do fim da sincronização anterior), para um POST forjado não disparar sincronizações completas em laço; o webhook que cai dentro da janela é descartado, não reenfileirado, então o banco só equaliza no próximo webhook com CRC diferente depois dela |
| Tamanho do que o webhook deixa guardado | Cada evento guarda só os primeiros 512 bytes do JSON (`eventsTruncated: true` e `payloadBytes`, o tamanho original, dizem que houve corte; um evento pequeno fica inteiro), e a lista tem no máximo 50 eventos. Com 60 webhooks de 64 KiB, o `db_state.json` passou de 17,6 MB para 41 KB, o overview de 6,4 MB para 87 KB e a mediana por POST de 51 ms para 3 ms (medido em 2026-12-09). O cabeçalho `X-SIMUT-Cfg` também só é guardado até 64 bytes |
| Permissões | `perms` só aceita os bits conhecidos de `SimutPermissions` (`0` a `32767` na v3.3.0-pro e `0` a `8191` nas anteriores, sempre dentro dos bits da conta de serviço `servidor`); `65535` não cria administrador |
| Conta de serviço | Reset de senha e exclusão da conta que o laboratório usa retornam `409` (`labServiceUser` no overview informa o nome) |
| Banco local | `db_state.json` é gravado em arquivo temporário e trocado por rename atômico: quem lê vê sempre um JSON inteiro. Um snapshot mais antigo nunca é gravado por cima de um mais novo: os pedidos do painel andam sob a trava por aparelho, e todo snapshot leva um carimbo de ordem tomado ANTES da leitura (na sincronização por webhook, que não pega a trava, o do instante em que ela foi pedida, não o do fim da leitura). A gravação não segura a trava do estado do backend, e pedidos que chegam juntos (webhooks, sincronizações) dividem uma só gravação, que leva o estado mais novo; cada pedido só responde depois de o arquivo ter a mudança dele. Webhooks em sequência gravam uma vez cada (o arquivo tem cerca de 41 KB): o evento aceito já está no arquivo quando a resposta sai. Se a gravação falhar (pasta sem permissão de escrita, disco cheio), o pedido não diz `200`: responde `500` do tipo `DbStateWriteFailed`, com o motivo e a pasta na mensagem, e o trace registra `Backend -> Banco` com `ok=false`. O estado novo fica na memória e entra no arquivo na próxima gravação que der certo (um webhook, ou *Sincronizar aparelho*). Um webhook com `X-SIMUT-Cfg` novo equaliza mesmo assim: o trace e a sincronização acontecem antes do `500`, a memória e o painel passam ao cfg do aparelho, e o trace da sincronização diz que só o `db_state.json` ficou para trás, com o motivo. Na subida o aparelho é lido uma vez, não quinze, e o trace diz que a carga não chegou ao arquivo. Em *criar usuário* e *redefinir senha*, que devolvem a senha temporária uma única vez, o `500` não cala a senha perdida: diz que a conta foi criada (ou a senha redefinida) no aparelho, que o `db_state.json` não foi gravado e por quê, e que por isso a senha temporária não é mostrada (ela não vai para o corpo do erro, nem para o trace, nem para o log); libere a pasta e redefina a senha dessa conta |
| Falhas | Nenhum erro inesperado fica sem resposta HTTP (500 com mensagem curta); falha da equalização assíncrona aparece no trace log. Uma conexão que cai (ou que o prazo do JDK corta) com o corpo do pedido pela metade vira uma linha no log, sem pilha: nada foi gravado, porque o corpo é lido antes de qualquer efeito. Com o simulador do aparelho fora do ar, `sim/reset` e `sim/panel-edit` respondem `502 SimulatorError`, com a mensagem dizendo que o simulador não respondeu e como subi-lo de novo (`bash lab/start_lab.sh`), e o trace registra a falha; as rotas que falam pelo SDK já respondiam `502 SimutException`. Um erro inesperado de verdade continua com a pilha |
| Cabeçalhos | Toda resposta **do backend** leva `Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` e `Referrer-Policy: no-referrer`. A exceção são os `400` que o próprio JDK gera antes de o pedido chegar ao backend (linha de requisição malformada, `%zz` no caminho, `Content-Length` inválido): nessas, o lab não é chamado e os cabeçalhos não vêm (conferido em 2026-12-09, JDK 25) |
| Desligamento | Para o HTTP primeiro e só depois fecha o registry (logout nos aparelhos) |

### Política de conteúdo (CSP) da página

A CSP de `GET /` é calculada do `index.html` que está no disco, então editar a página não exige mexer na política:

- `script-src` e `style-src` autorizam cada `<script>` e cada `<style>` inline pelo **hash SHA-256 do texto exato do bloco**. Um script injetado na página não roda.
- `default-src 'none'`: só `fetch` para a própria origem (`connect-src 'self'`) e imagem ou fonte embutida como `data:` (`font-src data:`).
- Cada relaxamento vale só para o que a página usa: handlers inline (`onclick=` etc., inclusive montados em JavaScript) trocam `script-src` por `'unsafe-inline'`, e atributos `style=` trocam `style-src`. A página atual não usa nenhum dos dois, e o `test_lab.py` falha se ela voltar a usar.

## Testes

O `lab/test_lab.py` (biblioteca padrão do Python) sobe dois simuladores e o lab em portas livres, exercita as defesas acima por HTTP cru, roda uma sonda Java no mesmo pacote do servidor, executa o `start_lab.sh` e o `stop_lab.sh` numa cópia da árvore e derruba tudo no fim, mesmo quando um teste falha. Os trabalhos lentos e independentes (a sonda, as subidas e paradas de scripts, a inundação de conexões paradas, o touch-test sem snapshot) rodam em paralelo ao backend, cada um com a sua pilha:

```bash
bash java/build_and_test.sh      # gera java/target/simut-sdk-0.4.1.jar
python3 lab/test_lab.py          # cerca de 92 s (73 testes, medido em 2026-12-17)
python3 lab/test_lab.py -k webhook
```

Use `SIMUT_SDK_JAR=<jar>` para testar com outro JAR e `SIMUT_LAB_DIR=<pasta lab/>` para rodar os mesmos testes contra uma cópia antiga do laboratório e ver cada teste falhar antes da correção (o `test_s17` confere o `java/build_and_test.sh` da árvore, que `SIMUT_LAB_DIR` não troca: para vê-lo falhar, rode o `test_lab.py` numa cópia antiga da árvore inteira). Os mutantes que sobreviveram à revisão de 2026-12-09 (a recusa de `NaN` e infinito em `asDouble`, o `.cssText` do padrão da CSP, o corpo cru repassado pelo panel-edit, o `kill -KILL` e o teste do dono do processo no `stop_lab.sh`) têm cada um um teste que falha quando a linha é desfeita; o do dono usa o PID 1 (de root) como "outro usuário" e é pulado, com o motivo escrito, onde o PID 1 é do mesmo usuário ou está oculto em `/proc`. O sexto, `equalsIgnoreCase` na conta de serviço, é equivalente e não tem teste: o aparelho compara o nome exato no login (`PasswordCheck.h`) e recusa criar uma conta cujo nome difere de outra só pela caixa (`users.dup` em `WebManager_Commit.cpp`), então nenhuma outra conta casa com `SIMUT_SERVICE_USER` só ao ignorar a caixa; o comentário em `rejectServiceAccount` registra isso.

## Interface: padrão Ângulo e desvios registrados

O painel (`web/index.html`) segue o Ângulo, o guia `ANGULO.md` do repositório [`simut-rx`](https://github.com/angeloINTJ/simut-rx) (cópia idêntica no `simut`): as variáveis vêm de `node design/build-tokens.mjs` do simut-rx, com a fonte display embutida como `data:font/woff2`. Conferido em 2026-12-09: 0 cor literal fora do bloco de tokens, só os raios de 6, 12 e 999 px, todo espaçamento em `var(--espaco-N)`, um botão primário, foco visível, rótulo em todo campo e contraste de pelo menos 4,5:1 nos dois temas. Desvios, cada um com o motivo:

1. Leituras do sensor e senha temporária em fonte mono 18/24, fora dos sete estilos de texto: alinha os dígitos (o simut-rx faz o mesmo em `.sensor-val`).
2. Larguras de layout fora de `espaco-*` (1360, 640, 280, 240, 220 e 96 px, 70ch): são dimensões, não distâncias, e as em px são múltiplas de 4.
3. Transições de 0,15 s em botão, aba e campo, que o guia não prevê; `prefers-reduced-motion` as desliga.
4. O seletor de aparelho usa o nome do aparelho no botão, não verbo e objeto: são opções com `aria-pressed`, e a selecionada tem borda no acento.
5. Avisos com borda de 1 px na cor do tom, como o `.notice-*` do simut-rx.
6. A fonte embutida exige `font-src data:` na CSP (17,7 kB numa linha só).
7. Sem ícones, sem seletor de tema (segue o sistema e respeita `localStorage['angulo:tema']`) e sem confirmação antes de excluir ou restaurar, como no painel anterior.
8. A cobertura de glifos da fonte display não foi conferida: texto fora do alfabeto do português cai na fonte do sistema.

As figuras da documentação (`docs/images/*.svg`) usam as mesmas cores e fontes: `tools/diagramas.py` as lê do bloco gerado de tokens do `web/index.html` e desenha um arquivo para cada tema, e `python3 tools/diagramas.py --check` reprova a rodada se esse bloco mudar sem as figuras serem desenhadas de novo.

Para o guia completo de produção (Tomcat 11, PostgreSQL e checklist), consulte [`docs/MANUAL.md`](../docs/MANUAL.md).
