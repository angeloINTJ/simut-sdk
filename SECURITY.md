# Política de Segurança (`simut-sdk`)

## Modelo de ameaça e boas práticas de integração

1. **O navegador (React) nunca fala direto com o aparelho SIMUT.**
   Apenas o backend Java 21 (Tomcat 11) deve manter credenciais da conta de serviço (`perms = 7433`) e o token `SIMUTSESS`.
2. **HTTP vs. HTTPS:**
   - Em **HTTP puro**, o SHA-256 em Latin-1 protege a senha em claro contra captura passiva (reutilização em outros sistemas), mas o hash capturado na rede ainda permite login. Use rede/VLAN isolada ou **HTTPS** no SIMUT.
   - Em **HTTPS**, as rotas de troca de senha (`/api/force_chpass` e `/api/login_chpass`) enviam a senha em texto puro para que o firmware aplique a política de força; nunca habilite envio em texto puro sobre HTTP.
3. **Limite de sessões e bloqueio por IP:**
   - Cada aparelho possui no máximo **3 vagas de sessão** e **1 sessão por conta**; nunca compartilhe a mesma conta entre processos concorrentes.
   - Senhas erradas disparam backoff exponencial por IP de origem (até 300 s).
4. **Webhook / telemetria não autenticados:**
   - O SIMUT não assina os POSTs que envia; `X-SIMUT-Uid`/`X-SIMUT-Cfg` podem ser forjados. Restrinja o endpoint por allowlist de IP/VLAN e configure `SimutClientRegistry.setSyncCooldown(...)` para limitar quantas coletas (login + 5 requisições) um atacante consegue disparar contra cada placa. Custo do cooldown: um POST que chega dentro da janela é descartado sem coleta, e o banco só se equaliza no próximo POST depois dela (a telemetria periódica do aparelho traz o mesmo `X-SIMUT-Cfg` de novo).
5. **Segredos em logs:**
   - `SimutConfig`, `CreatedUser` e `CommitResult.IssuedCredential` mascaram senhas no `toString()`. Ainda assim, não registre `getConfig().password()`, `temporaryPassword()` nem `getResponseBody()` de exceções em logs persistentes.
6. **Simulador e laboratório:**
   - O simulador escuta em `127.0.0.1` por padrão e o Compose publica as portas só em loopback: as senhas padrão e as rotas `/_sim/*` não exigem autenticação e nunca devem ficar expostas na LAN.
   - O servidor do laboratório (`lab/`) escuta só em `127.0.0.1`. Nas rotas `/api/lab/*` ele valida `Host` (DNS rebinding) e `Origin`, exige `X-Requested-With: SimutLab` e `Content-Type` exatamente `application/json` (CSRF), e limita o corpo a 64 KiB e o JSON a 64 níveis. O webhook `/webhook/simut` não tem como ser autenticado (o SIMUT não assina seus POSTs): ele recusa qualquer pedido com `Origin` (o firmware não manda; o navegador sempre manda), `uid` ausente ou desconhecido, e o registry aplica cooldown de 1 s por aparelho. Toda resposta do backend leva `Content-Security-Policy` (scripts e estilo inline autorizados por hash do conteúdo), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` e `Referrer-Policy: no-referrer` (os `400` que o próprio servidor HTTP do JDK gera antes do handler, para pedido malformado, saem sem eles). Reproduza essas defesas no backend de produção.
7. **Segredos no repositório:**
   - Nunca versione senhas reais de bancada/produção, tokens ou chaves privadas. O portão [`tools/scan_secrets.py`](tools/scan_secrets.py) verifica os arquivos rastreados e os não rastreados que o `.gitignore` não exclui, inclusive binários (um binário só passa se estiver na allowlist explícita), e reprova o `ci_local.py`. O `.gitignore` já exclui `*.p8 *.key *.p12 *.pfx *.jks *.keystore *.der`.
   - **O portão acusa** chave privada (PEM, OpenSSH, PGP) e as extensões acima; token do GitHub (`ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_`, `github_pat_`); chave de acesso AWS (`AKIA`, `ASIA`); token do Slack (`xoxb-` e afins) e webhook do Slack (`hooks.slack.com/services/...`); chave do Google (`AIza`); JWT (`eyJ`); chave da Anthropic (`sk-ant-`); chave da OpenAI (`sk-proj-`, `sk-svcacct-`, `sk-admin-` e a legada, `sk-` com 48 alfanuméricos); chave Stripe de produção (`sk_live_`, `rk_live_`); token do npm (`npm_`); token do GitLab (`glpat-`); chave do SendGrid (`SG.`); token de bot do Telegram (id numérico, dois-pontos e 35 caracteres).
   - **O portão não acusa** (limite de propósito; o `--selftest` tem um caso para cada item): senha em atribuição (`password = "..."`) e credencial em URL (`https://usuario:senha@host`), porque os testes e a documentação usam senhas de exemplo; segredo AWS sem o id da chave (a chave secreta de 40 caracteres, sozinha); chave de teste ou publicável da Stripe (`sk_test_`, `pk_live_`); e qualquer fornecedor fora da lista acima. Esses casos dependem da revisão humana: confira à mão antes de versionar.

## Reportando vulnerabilidades

Não abra issues públicas para falhas de segurança. Entre em contato diretamente com o mantenedor (`angeloINTJ`) pelo perfil do GitHub com passos de reprodução e impacto estimado.
