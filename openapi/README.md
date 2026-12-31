# OpenAPI — Contrato da API do SIMUT

Especificação **OpenAPI 3.1** ([`simut-api.yaml`](simut-api.yaml)) focada nas rotas usadas pela integração entre servidor e aparelhos SIMUT.

Descreve o firmware simut-pro **v3.0.4-pro**, a primeira versão suportada ([escopo de suporte](../README.md#escopo-de-suporte)), a **v3.1.0-pro**, de 2026-12-12, a **v3.1.1-pro**, de 2026-12-13, que não mudou a API, a **v3.2.4-pro**, de 2026-12-20, a **v3.2.5-pro**, de 2026-12-25, a **v3.2.6-pro**, de 2026-12-26, a **v3.3.0-pro** e a **v3.3.1-pro**, de 2026-12-28, além da **v3.4.0-pro** e da **v3.4.1-pro**, de 2026-12-30. Onde a v3.0.4-pro e as mais novas diferem, o contrato marca a versão em que cada comportamento começou, e a marca vale também para as versões seguintes; o que não traz marca vale em todas. A versão do contrato (`info.version`) é a do `simut-sdk` que o traz: hoje, `0.4.0`.

## Como validar localmente

Requer Python 3 com `pyyaml` e `jsonschema`:

```bash
python3 openapi/validate_openapi.py
```

O validador aplica 53 regras e lista todos os achados (não para no primeiro); sai `0` sem achados, `1` com achados e `2` se não conseguiu ler o arquivo. Entre elas:
- estrutura OpenAPI `3.1.x`, YAML sem chave repetida em nenhum nível, só chaves válidas (ou `x-*`) na raiz, em Path Item, Operation, Parameter, RequestBody, Response, MediaType e Header, `operationId`s únicos, `summary`, parâmetros com `name` e `in` válido, e códigos de resposta (`100`..`599`, `1XX`..`5XX` ou `default`) com `description`;
- inventário das 21 operações esperadas (remover uma rota reprova) e dos status e cabeçalhos de resposta de cada uma, com o `required` do cabeçalho: remover o `409` de `commit_all`, o `429` de `/api/calib` ou o `Retry-After` do `429` de `login_init` reprova;
- toda rota `/api/*` do contrato fora das quatro isentas da barreira de troca de senha (`login`, `login_init`, `perms`, `force_chpass`; o firmware isenta sete, e `/api/logout`, `/api/lang` e `/api/logcodes` não são operações deste contrato) documenta o `409` com o corpo real;
- parâmetros de template `{x}` declarados com `in: path` e `required: true`; requisitos de `security` apontando para esquemas existentes;
- resolução de todo `$ref` interno e tipo do alvo (schema só aponta para `components/schemas`);
- todo schema, de `components` ou inline, válido em JSON Schema 2020-12 e só com palavras-chave do JSON Schema 2020-12, da OAS 3.1 ou `x-*` (`requird` e `maxLenght` reprovam);
- amostras positivas (94, os corpos reais da v3.0.4-pro e, das versões mais novas, corpos escritos a partir do contrato, sem captura de uma placa) e negativas (132) para os limites de segurança: teto de `perms <= 32767`, ação `perm` (v3.1.0-pro: `id` 1..31, `perms` 0..8191 até a v3.2.6-pro e 0..32767 a partir da v3.3.0-pro, os três campos obrigatórios), `log_n` 2..64 e `t_port` 0..65535 ou `""` (v3.1.0-pro), `slot <= 15` (inclusive `?sensor=` em `GET /api/status` e `SensorDetailResponse`), `hwId`, PIN maiúsculo, janela `maint <= 30 dias`, `id` 0 (admin) que a API não apaga nem reseta, no máximo 16 itens por lista, enums, `const`, campos obrigatórios, corpos fechados das dez respostas de forma fixa (sem propriedade a mais), e os três corpos do `403` de `commit_all` apontados para a resposta da operação e limites em bytes (`x-max-bytes`), os oito do contrato (nomes e `_payload`), cada um com uma amostra exatamente no limite e outra 1 byte acima. Três deles estão em corpos de pedido inline (`user` de `login` e de `login_chpass`, `_payload` de `commit_all`), que não têm nome em `components`: a amostra aponta para o `requestBody` da operação.

Cada regra tem mutantes em [`tools/check_openapi_mutants.py`](../tools/check_openapi_mutants.py) (434 mutantes atribuídos à regra certa e 23 controles, medidos em 2026-12-31): remover qualquer regra do validador faz esse portão reprovar. A tabela dos oito `x-max-bytes` gera os mutantes que apagam, baixam 1 byte e sobem 1 byte cada limite, e a das dez respostas fechadas gera um mutante por restrição (fechamento, cada campo obrigatório, cada constante, cada enum); o portão reprova se a spec ganhar uma restrição que a tabela não lista. A tabela das sete faixas numéricas (`perms` de `add`, `id` e `perms` de `perm`, `log_n` e `t_port`, no `commit_all` e no `GET /api/config`) gera os mutantes que relaxam e que apertam cada borda em um passo.

## Como usar o contrato

- **Visualização / testes manuais:** importe `openapi/simut-api.yaml` no Swagger Editor, Redocly, Insomnia, Postman ou no cliente HTTP do IntelliJ IDEA.
- **Referência para o backend Java 21:** os schemas `CommitPayload`, `CommitResponse`, `UserAccount`, `SensorsResponse`, `AlarmsResponse`, `StatusResponse` e `AlarmLineEvent` definem os modelos exatos de entrada/saída.

## Matriz rápida de rotas e permissões

| Método e Rota | Permissão | Observação principal |
|---|---|---|
| `GET /api/login_init` | Pública | Entrega `nonce` (60 s, 1 tentativa) e `locked`/`lockSec` |
| `POST /api/login` | Pública | `pass` sempre em SHA-256 hex (Latin-1); destino vem em `redirect` |
| `GET /logout` | Pública / Token | `204` com qualquer `Authorization` sem `Cookie`; `302` com `Cookie` ou sem nenhum dos dois cabeçalhos |
| `GET /api/perms` | Sessão | Retorna `perms` e `mc: 1` se houver troca de senha pendente |
| `POST /api/force_chpass` | Sessão (`mc=1`) | HTTP = SHA-256 hex Latin-1; HTTPS = texto puro UTF-8 |
| `POST /api/login_chpass` | Pública + `nonce` | Troca voluntária pré-auth; mesma regra HTTP vs. HTTPS; em HTTPS, `oldpass` de 64 bytes é o SHA-256 da senha atual (v3.1.0-pro) |
| `GET /api/sec_status` | `PERM_USER_MGR` | Tabela de bloqueios de login por IP |
| `GET /api/users` | `PERM_USER_MGR` | Lista contas ativas (`id`, `name`, `perms`, `pin`); na v3.1.0-pro, sempre com a conta `server` |
| `GET` e `POST /api/dash_layout` | `DASHBOARD` | Layout por conta na v3.3.0-pro, com `layout=` para restaurar o padrão e painel `mem` a partir da v3.3.1-pro |
| `GET` e `POST /api/term` | `TERMINAL_VIEW` | Consulta e controle de `syslog` e `tel` na v3.3.0-pro, além de `mem` e `flash` na v3.3.1-pro |
| `GET /api/status` | `PERM_DASHBOARD` | Identidade (`uid`, `ver`, `cfg`), métricas, `sys.mcut`/`metr.tmn`/`metr.tmx` (v3.2.5-pro+) e leituras; `?sensor=<slot>` devolve detalhes do slot (v3.2.5-pro+, `tot` corrigido na v3.2.6-pro) |
| `GET /api/config` | `PERM_SYS_CONFIG` | Inclui política de PIN (`pin_min`, `pin_max`, `pin_kb`, `pin_alpha`), `t_port` guardada (na v3.1.0-pro, `0` = porta do transporte) e, na v3.1.0-pro, `log_n` |
| `GET /api/sensors` | `PERM_SYS_CONFIG` | Catálogo de tipos e slots (11 ou 16) (`403` também sem sessão) |
| `GET /api/alarms` | `PERM_SYS_CONFIG` | Limites, alarme ativo (`active`) e `maint` restante |
| `POST /api/commit_all` | `SYS_CONFIG` / `NET_CONFIG` / `USER_MGR` | `_payload` form-urlencoded (<= 6144 B); sempre ler `rejected`; `users.actions` até 16 (a 17ª some sem recusa); ação `perm` na v3.1.0-pro |
| `GET /api/calib` | `PERM_CALIB` | Relógio, versão do cadastro, identidade e curvas por canal. Desde a v3.4.0-pro, `blocked` indica bloqueio por falta de calibração |
| `POST /api/calib` | `PERM_CALIB` | JSON cru (`application/json`); renomeia DS18B20 pareados ao vivo (sem reboot) e persiste em `/calib.csv` |
| `POST /api/action` | `PERM_SYS_CONFIG` | `reboot`, `tel_sync`, `tel_reset`, `sensor_scan`, `scan_results`, `sensor_wipe`, `sensor_accept` |
| Webhook `alarmLineEvent` | — (Outbound) | `POST` do SIMUT com `X-SIMUT-Uid` e `X-SIMUT-Cfg` |

Desde a v3.4.0-pro, o resumo em `GET /api/status` só envia `cb` quando há bloqueio por calibração. O detalhe por slot envia `cb` igual a `0` ou `1`. Em `POST /api/calib`, o cadastro com `{"sensors":[{"slot":1,"default":true}]}` funciona sem NTP. A versão armazenada avança mesmo sem hora válida. A v3.4.1-pro preserva essas regras.

Na v3.3.0-pro, `DISPLAY_VIEW` (`0x2000`) libera capturas e espelhamento do display. `TERMINAL_VIEW` (`0x4000`) libera os canais de diagnóstico, incluindo os monitores de RAM e flash na v3.3.1-pro. O canal `tel` pode incluir os tempos de DNS, TCP, TLS e HTTP nessa versão. As contas de serviço de fábrica não incluem esses bits. A máscara de administrador completo (`0xFFFF`) continua fora de `add` e `perm`.

## Cuidados essenciais na implementação

1. **Uma requisição por vez por aparelho:** serialize chamadas por `uid`.
2. **Não envie `\uXXXX`:** o firmware grava escapes Unicode literalmente; envie UTF-8 direto.
3. **Não misture `Cookie` com `Bearer`:** se houver header `Cookie`, o aparelho ignora `Authorization: Bearer`.
4. **`503` com e sem `Retry-After`:** só o `503` do painel em uso traz `Retry-After` (transitório; repita depois). `no memory` no `commit_all`, `unavailable` no `/api/action` e `NTP not synced` no `/api/calib` vêm sem ele: são condições duradouras e não adianta repetir.
5. **Renomear sensor reinicia o aparelho:** alterações em `slots.s[].name` retornam `"reboot": true, "reboot_for": ["slots"]`. Agrupe renomeações num único `commit_all`.
6. **`409 Password change required` em qualquer rota `/api/*`:** a sessão de uma conta com troca de senha pendente (`mc: 1`) recebe `{"error":"Password change required","next":"/api/force_chpass"}` em toda rota `/api/*` fora das sete que o firmware isenta (`/api/force_chpass`, `/api/logout`, `/api/login`, `/api/login_init`, `/api/lang`, `/api/logcodes` e `/api/perms`; deste contrato, `login`, `login_init`, `perms` e `force_chpass`), em qualquer `op` de `/api/action` e também em `login_chpass`, que é pública mas passa pela barreira quando o pedido traz o token de uma sessão viva: um `Cookie` com `SIMUTSESS=<token>` ou, sem nenhum `Cookie`, `Authorization: Bearer <token>`. Um `Cookie` sem esse token ou um `Authorization` de outro esquema não conta; ainda assim, não envie credencial de sessão nessa rota. Conclua `POST /api/force_chpass` e repita.
7. **`403` tem dois corpos (e `commit_all` uma variante):** `{"error":"Forbidden"}` (sem a permissão, ou sem sessão em `/api/sensors` e `/api/calib`) e, num aparelho sem licença ativa, `{"error":"License required","licensed":false,"verdict":"<nome>"}` para qualquer conta com sessão válida em toda rota fechada (`perms`, `status` e `force_chpass` seguem abertas). Distinga os dois pelo campo `error`. No `commit_all`, a recusa de uma seção do `_payload` é `{"error":"Forbidden","section":"<seção>"}`, com a primeira seção que a conta não pode tocar (`sys`, `slots`, `calib`, `alarms`, `net` ou `users`): em `Forbidden`, a presença de `section` separa a recusa da seção da recusa de entrada.
8. **Nomes se medem em bytes, não em caracteres:** o firmware recusa o nome de conta acima de 15 bytes e o de slot, de aparelho e de login acima de 31 (`isValidName` usa `strlen`); o `_payload`, acima de 6144 bytes. `maxLength` conta caracteres e só barra o excesso óbvio: com acentos, confira `len(texto.encode("utf-8"))` (o contrato registra o limite em `x-max-bytes`).
9. **Até 16 ações de `users` por pedido, nas duas versões:** a 17ª e as seguintes são descartadas sem recusa, e `rejected` não as nomeia. Mande no máximo 16 e confira o resultado com `GET /api/users`.
10. **Ação `perm` (v3.1.0-pro):** `{"type":"perm","id":<1..31>,"perms":<0..32767>}` grava só os bits de permissão de uma conta, sem reiniciar o aparelho. Até a v3.2.6-pro o teto de `perms` é 8191. Os três campos são obrigatórios: um `perms` ausente é recusado, nunca lido como `0`. Quem pode mudar quem está em `UserActionPerm`; a recusa vem em HTTP `200`, com `users.id` (a conta) ou `users.perms` (os bits). A v3.0.4-pro não conhece a ação e responde `users.type`.
11. **Conta `server` (v3.1.0-pro):** todo aparelho tem uma, criada com `perms` `7433`, uma senha aleatória que ninguém conhece, troca obrigatória no primeiro login e sem PIN (num aparelho de fábrica, no slot 2). Para obter a senha, um admin envia o `reset` dela: o `creds` da resposta traz uma senha de uso único de 8 caracteres, e as rotas `/api/*` respondem `409`, fora as isentas da barreira de troca de senha, até `POST /api/force_chpass`. `del` e `pin` sobre ela respondem `users.id`; `add` com o nome `server`, em qualquer caixa, responde `users.name`. Na v3.0.4-pro `server` é uma conta comum.
12. **`t_port` `0` e `log_n` (v3.1.0-pro):** `sys.t_port` aceita `0..65535` e `""`; `0` é a porta própria do transporte (80 em HTTP, 443 em HTTPS, 1883 em MQTT, 8883 em MQTTS), e `GET /api/config` devolve o `0` guardado, não a porta resolvida. A v3.0.4-pro aceitava `1..65535` (de fábrica, `80`) e recusava `""` e `0`. `sys.log_n` (`2..64`, de fábrica `6`) fora da faixa responde `rejected: ["log_n"]`; dentro dela e diferente do guardado, `"reboot": true` e `"reboot_for": ["web"]`. O aparelho guarda `0` até a primeira gravação, então nele até o `6` reinicia uma vez: não reenvie `log_n` sem querer mudá-lo.
13. **`login_chpass` em HTTPS, `oldpass` de 64 bytes (v3.1.0-pro):** é tomado como o SHA-256 da senha atual; qualquer outro tamanho é transformado em hash como antes. A v3.0.4-pro sempre o transformava em hash.
14. **Janela de teste pós-OTA, `no memory` e `/calib.csv` (v3.2.4-pro):** durante a janela de teste pós-OTA no Pico 2 W (gravação retida), `POST /api/commit_all` sem `_dry=1` nem `_nosave=1` responde `503` com `Retry-After: 60` (`{"error":"Updating — try again shortly."}`; antes respondia `500 {"error":"save failed"}`). O `503` `no memory` (sem `Retry-After`) agora pode ocorrer em qualquer `POST /api/commit_all`, não só em `_dry=1` ou `_nosave=1`. Além disso, `commit_all` (`slots` ou `calib`) passa a sincronizar `name` e `hwId` em `/calib.csv` para sondas DS18B20 pareadas (ainda com reinício; `/api/calib` segue sendo a única rota ao vivo sem reinício).
15. **Detalhes por sensor, temperatura da MCU e `503 low_rssi` (v3.2.5-pro e v3.2.6-pro):** `GET /api/status?sensor=<slot>` (`0..15`) devolve `SensorDetailResponse` (`400` se inválido, `404` se inativo; firmwares anteriores ignoram o parâmetro), e na `v3.2.6-pro` o campo `tot` passa a contabilizar leituras bem-sucedidas em todas as famílias (`DS18B20`, `DHT22`, `BME280`, `BMP280`). Sem `?sensor=`, `GET /api/status` inclui `sys.mcut`, `metr.tmn` e `metr.tmx`. Em `POST /api/action?op=tel_sync`, Wi-Fi conectado abaixo de `-88 dBm` responde `503` **sem** `Retry-After` (`{"ok":false,"error":"low_rssi","rssi":...,"min":-88}`): condição durável, não repita em laço.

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

Como o `SimutClient` cumpre os cuidados acima sobre a ordem das chamadas, o `503` com e sem `Retry-After`, o `409` e o `403`. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.
