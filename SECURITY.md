# Política de Segurança (`simut-sdk`)

## Modelo de ameaça e boas práticas de integração

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/arquitetura-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/arquitetura.svg">
  <img src="docs/images/arquitetura.svg" alt="Diagrama do ambiente suportado de ponta a ponta: o navegador do operador, com o front React e TypeScript, chama o servidor do front ou proxy reverso, sem o token; esse servidor, com Node.js, guarda o token da API e chama o backend em /simut/api/* com Authorization: Bearer e o token; o backend roda no Tomcat, sobre Ubuntu Server e Java, com o ApiAccessFilter, o DevicesApiServlet, o SimutWebhookServlet e, dentro do simut-sdk, o SimutClientRegistry com um SimutClient por aparelho; o backend chama cada aparelho SIMUT pelo SDK, em HTTP ou HTTPS, uma chamada por vez; cada aparelho envia por POST a telemetria e a segunda linha de alarmes ao webhook; o backend guarda os dados no PostgreSQL, pelo JDBC; e o front nunca fala com o aparelho." width="832">
</picture>

Quem fala com quem: o front só com o backend, o backend com cada aparelho pelo SDK, e cada aparelho com o webhook do backend. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

1. **O navegador (React) nunca fala direto com o aparelho SIMUT.**
   Apenas o backend Java 21 (Tomcat 11) deve manter as credenciais da conta de serviço: a `server` do aparelho na v3.1.0-pro, ou uma criada à mão com esse nome na v3.0.4-pro, com `perms = 7945`, ou `7433` sem renomeação ao vivo, como no [MANUAL §2](docs/MANUAL.md#a-conta-de-serviço-no-simut) e o token `SIMUTSESS`.
2. **HTTP vs. HTTPS:**
   - Em **HTTP puro**, quem enxerga a rede entre o servidor e o aparelho lê e reaproveita:
     - o hash SHA-256 da senha da conta de serviço, que vale como a senha: o `nonce` não entra no hash, então o hash capturado faz login;
     - o token de sessão (`Authorization: Bearer`) da conta de serviço, que tem `USER_MGR`, até a sessão expirar;
     - a senha temporária de cada conta criada ou redefinida, que volta em `creds` na resposta do commit;
     - na troca de senha, o hash da senha nova, que também vale como ela.

     O SHA-256 só evita que a senha em texto apareça na rede. Ele não tem sal, e uma senha curta (o firmware aceita 8 caracteres com uma letra e um dígito) se descobre por força bruta a partir de uma captura. Fora de uma VLAN só dos aparelhos, use **HTTPS** no SIMUT, com o certificado do aparelho fixado no `SSLContext` ([MANUAL §4](docs/MANUAL.md#o-que-o-simutclient-e-o-simutclientregistry-fazem-internamente-por-você)), e uma senha longa na conta de serviço.
   - Em **HTTPS**, as rotas de troca de senha (`/api/force_chpass` e `/api/login_chpass`) enviam a senha em texto puro para que o firmware aplique a política de força; nunca habilite envio em texto puro sobre HTTP.
3. **Limite de sessões e bloqueio por IP:**
   - Cada aparelho possui no máximo **3 vagas de sessão** e **1 sessão por conta**; nunca compartilhe a mesma conta entre processos concorrentes.
   - Senhas erradas disparam backoff exponencial por IP de origem (até 300 s).
4. **Webhook / telemetria (`t_key`):**
   - O SIMUT não assina criptograficamente os POSTs que envia, mas quando `t_key` está preenchida ele envia a chave em cada POST das duas linhas: `Authorization: Bearer <t_key>`, ou o cabeçalho `Nome: valor` quando `t_key` contém `:`. Sem `t_key` (ou em HTTP puro), `X-SIMUT-Uid`/`X-SIMUT-Cfg` podem ser forjados. Configure `t_key` (e confira no servidor em tempo constante com `SIMUT_WEBHOOK_KEY`), restrinja o endpoint por allowlist de IP/VLAN e configure `SimutClientRegistry.setSyncCooldown(...)` (o padrão é zero, sem intervalo; o exemplo Tomcat usa 5 s) para limitar quantas coletas (login + 5 requisições) um atacante consegue disparar contra cada placa. Custo do cooldown: um POST que chega dentro da janela é descartado sem coleta, e o banco só se equaliza no próximo POST depois dela (a telemetria periódica do aparelho traz o mesmo `X-SIMUT-Cfg` de novo).
5. **Identidade do aparelho, redirecionamentos e respostas hostis:**
   - O `SimutClientRegistry` confere o `serial` anunciado no `login_init` contra o uid registrado antes de mandar o hash da senha: um endereço que passou a ser de outra placa não recebe a senha nem tem os dados gravados como se fosse o aparelho cadastrado. Quem responde com o serial certo de propósito passa por essa conferência; contra isso, use HTTPS com o certificado do aparelho fixado.
   - O SDK recusa, com `IllegalArgumentException`, um `HttpClient` que segue redirecionamentos: um redirecionamento do `/api/login` levaria o hash da senha (e, por HTTPS, as senhas de uma troca) a outro host.
   - Toda resposta do aparelho tem prazo e teto. O `requestTimeout` (10 s nas fábricas do `SimutConfig`) vale para a resposta inteira, e não só para o começo dela, e um corpo acima de 256 KiB é recusado. Uma resposta que para no meio, que não acaba ou que anuncia um `Content-Length` enorme vira `SimutException` e libera a fila do aparelho, em vez de prender a chamada para sempre ou esgotar a memória da JVM ([medições](docs/VERIFICATION.md#preparação-da-010-2026-12-10-host)).
6. **Segredos em logs:**
   - `SimutConfig`, `CreatedUser` e `CommitResult.IssuedCredential` mascaram senhas no `toString()`. Ainda assim, não registre `getConfig().password()`, `temporaryPassword()` nem `getResponseBody()` de exceções em logs persistentes.
   - As mensagens das exceções do SDK trazem no máximo 200 caracteres do corpo que o aparelho mandou, com os caracteres de controle (CR, LF, ESC e afins) trocados por `?`, para que um aparelho, ou quem responde no endereço dele, não forje linhas no log. O uid recebido num webhook passa pela mesma limpeza nas mensagens do `SimutClientRegistry`. O `getResponseBody()` guarda o texto inteiro, sem limpeza: trate-o como entrada não confiável.
7. **Simulador e laboratório:**
   - O simulador escuta em `127.0.0.1` por padrão e o Compose publica as portas só em loopback: as senhas padrão e as rotas `/_sim/*` não exigem autenticação e nunca devem ficar expostas na LAN.
   - O servidor do laboratório (`lab/`) escuta só em `127.0.0.1`. Nas rotas `/api/lab/*` ele valida `Host` (DNS rebinding) e `Origin`, exige `X-Requested-With: SimutLab` e `Content-Type` exatamente `application/json` (CSRF), e limita o corpo a 64 KiB e o JSON a 64 níveis. O webhook `/webhook/simut` do laboratório não exige `t_key`: ele recusa qualquer pedido com `Origin` (o firmware não manda; o navegador sempre manda), `uid` ausente ou desconhecido, e o registry aplica cooldown de 1 s por aparelho. Toda resposta do backend leva `Content-Security-Policy` (scripts e estilo inline autorizados por hash do conteúdo), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` e `Referrer-Policy: no-referrer` (os `400` que o próprio servidor HTTP do JDK gera antes do handler, para pedido malformado, saem sem eles). Reproduza essas defesas no backend de produção (junto da conferência de `t_key`).
8. **Segredos no repositório:**
   - Nunca versione senhas reais de bancada/produção, tokens ou chaves privadas. O portão [`tools/scan_secrets.py`](tools/scan_secrets.py) verifica os arquivos rastreados e os não rastreados que o `.gitignore` não exclui, inclusive binários (um binário só passa se estiver na allowlist explícita), e reprova o `ci_local.py`. O `.gitignore` já exclui `*.p8 *.key *.p12 *.pfx *.jks *.keystore *.der`.
   - **O portão acusa** chave privada (PEM, OpenSSH, PGP) e as extensões acima; token do GitHub (`ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_`, `github_pat_`); chave de acesso AWS (`AKIA`, `ASIA`); token do Slack (`xoxb-` e afins) e webhook do Slack (`hooks.slack.com/services/...`); chave do Google (`AIza`); JWT (`eyJ`); chave da Anthropic (`sk-ant-`); chave da OpenAI (`sk-proj-`, `sk-svcacct-`, `sk-admin-` e a legada, `sk-` com 48 alfanuméricos); chave Stripe de produção (`sk_live_`, `rk_live_`); token do npm (`npm_`); token do GitLab (`glpat-`); chave do SendGrid (`SG.`); token de bot do Telegram (id numérico, dois-pontos e 35 caracteres).
   - **O portão não acusa** (limite de propósito; o `--selftest` tem um caso para cada item): senha em atribuição (`password = "..."`) e credencial em URL (`https://usuario:senha@host`), porque os testes e a documentação usam senhas de exemplo; segredo AWS sem o id da chave (a chave secreta de 40 caracteres, sozinha); chave de teste ou publicável da Stripe (`sk_test_`, `pk_live_`); e qualquer fornecedor fora da lista acima. Esses casos dependem da revisão humana: confira à mão antes de versionar.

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

O caminho de uma chamada com os limites que a lista acima descreve: a trava por aparelho, o prazo e o teto de tamanho de cada resposta, e a exceção de cada status. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/equalizacao-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/equalizacao.svg">
  <img src="docs/images/equalizacao.svg" alt="Sequência da equalização por X-SIMUT-Cfg entre o aparelho SIMUT, o backend no Tomcat e o PostgreSQL: o aparelho envia o POST da telemetria ou da segunda linha de alarmes ao webhook, com X-SIMUT-Uid e X-SIMUT-Cfg e um array JSON; o backend recusa o que não confere, grava as leituras ou os eventos com ON CONFLICT DO NOTHING e responde ao aparelho sem esperar a releitura; se o X-SIMUT-Cfg difere do CRC guardado, o webhook chama syncIfConfigChangedAsync e o SimutClientRegistry lê o aparelho fora da thread do pedido, com o SimutClient e fetchSnapshot, em GET /api/status, /api/config, /api/sensors, /api/alarms e /api/users; por fim o backend grava o estado no PostgreSQL, numa transação." width="832">
</picture>

O `POST` do aparelho, que não vem assinado criptograficamente (mas leva `t_key` quando configurada): as recusas do webhook, com o status e o código de cada uma, e o que só acontece depois delas. A figura é desenhada a partir do código por `tools/diagramas.py`, e o CI confere que ela ainda bate com ele.

## O exemplo Tomcat (`examples/tomcat11-postgresql/`)

O exemplo é feito para ser copiado, então vem fechado por padrão. Ele:

- só abre a API do front com `Authorization: Bearer <SIMUT_API_TOKEN>` (32 caracteres ou mais, comparado em tempo constante); sem o token configurado, a API responde `503` e o webhook segue funcionando;
- grava no log uma linha por `PUT` que chega ao aparelho (origem, uid, slot, limites e resultado) e responde `429` a um segundo `PUT` para o mesmo aparelho enquanto o primeiro não terminou;
- responde todo erro em JSON, sem stack trace nem versão do Tomcat, com `X-Content-Type-Options: nosniff`;
- no webhook, recusa pedido com `Origin`, uid fora de `simut_devices`, IP de origem diferente do cadastrado, chave de telemetria inválida (quando `SIMUT_WEBHOOK_KEY` está definida), corpo acima de 256 KiB e `Content-Type` ou JSON inválidos, e relê cada aparelho no máximo a cada 5 s;
- recebe senhas e token por variáveis de ambiente, num arquivo `0600` do root entregue pelo systemd, nunca pela linha de comando.

Fica com quem o adota, e o [README dele](examples/tomcat11-postgresql/README.md#o-que-fica-por-sua-conta) diz como:

- o login dos usuários do front e a decisão de quem muda qual aparelho (o token é de serviço e nunca vai para o navegador);
- TLS entre o navegador e o backend, no proxy;
- o firewall e o endereço do conector, a `ErrorReportValve` sem versão no `server.xml` e um limite para o volume do log;
- o `RemoteIpValve` confiando só no IP do proxy (o padrão confia em todas as redes privadas e anula a checagem de IP do webhook);
- um papel do PostgreSQL só com `SELECT`, `INSERT`, `UPDATE` e `DELETE` para a aplicação (o passo 3 cria o dono do banco), e uma instância do Tomcat só dela: outro aplicativo na mesma JVM lê as variáveis de ambiente.

## Conferir o que você baixou

Cada JAR de uma versão, no Maven Central e na [release no GitHub](https://github.com/angeloINTJ/simut-sdk/releases), vem assinado pela chave de release do projeto (a partir da `0.3.0`; as versões `0.1.0`–`0.2.3` foram assinadas pela chave anterior `7B15 AC1A 4822 C9CE 9370  FA39 DA33 3BAE BAC5 64BA`):

- **Impressão digital:** `BC90 6851 3764 02F3 4A1A  86C6 58F2 5D08 C453 4CE3`
- **Chave:** RSA de 4096 bits, só de assinatura, criada em 2026-12-26 e válida até 2028-12-25.
- **Identidade:** `Ângelo Moisés Alves <117550822+angeloINTJ@users.noreply.github.com>`
- **Servidores de chaves:** `keyserver.ubuntu.com` e `keys.openpgp.org`. O segundo guarda a chave sem nome e sem e-mail, porque só publica a identidade depois de confirmar o e-mail.

Na pasta com os arquivos baixados da release:

```bash
gpg --keyserver hkps://keyserver.ubuntu.com --recv-keys BC906851376402F34A1A86C658F25D08C4534CE3
gpg --verify simut-sdk-0.3.0.jar.asc simut-sdk-0.3.0.jar
sha256sum --check --ignore-missing SHA256SUMS
gh attestation verify simut-sdk-0.3.0.jar --repo angeloINTJ/simut-sdk \
  --signer-workflow angeloINTJ/simut-sdk/.github/workflows/release.yml
```

- **`gpg --verify`:** tem de dizer `Good signature` e mostrar a impressão digital acima. O aviso de que a chave não está certificada por uma assinatura confiável só quer dizer que você não a assinou no seu chaveiro: quem prova a origem é a impressão digital.
- **`sha256sum`:** tem de dizer `OK` em cada arquivo baixado.
- **`gh attestation verify`:** tem de terminar em `Verification succeeded!` nas releases publicadas pelo workflow `release.yml`. Ele confere a atestação de procedência que o workflow de release gravou para o SHA-256 do JAR: a assinatura, o repositório e, com o `--signer-workflow`, o próprio workflow. Só com o `--repo`, a atestação de qualquer workflow deste repositório passaria. O comando existe a partir do `gh` 2.49.0. *(Releases publicadas localmente, sem rodar o GitHub Actions, trazem as assinaturas GPG e o `SHA256SUMS`, mas não a atestação SLSA do `release.yml`.)*

No Maven Central, cada arquivo, o pom também, tem o seu `.asc` ao lado, conferido pela mesma chave.

## Versões suportadas

Só a versão mais recente do `simut-sdk` recebe correções de segurança, dentro do [escopo de suporte](README.md#escopo-de-suporte): firmware simut-pro v3.0.4-pro ou mais novo e o ambiente Ubuntu Server + Tomcat 11 + Java 21 + PostgreSQL.

## Reportando vulnerabilidades

Não abra issue pública para falha de segurança. Use o relato privado do GitHub: na aba **Security** do repositório, **Report a vulnerability** (<https://github.com/angeloINTJ/simut-sdk/security/advisories/new>). Só o mantenedor vê o relato. Inclua os passos para reproduzir, as versões do SDK e do firmware e o impacto estimado.

O canal cobre tudo o que este repositório publica: o SDK, o contrato, o simulador, o exemplo e o laboratório.
