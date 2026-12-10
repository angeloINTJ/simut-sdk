# AGENTS.md — Manual Operacional de Desenvolvimento (`simut-sdk`)

Instruções persistentes para humanos e agentes de IA que trabalham neste repositório, seguindo o padrão do projeto [`simut`](https://github.com/angeloINTJ/simut/blob/main/AGENTS.md).

## 1. Princípios obrigatórios

- **A barreira não move para IA:** todo código gerado por IA passa exatamente pelos mesmos portões, testes e revisões que código humano.
- **Medição antes de afirmação:** todo número citado em código, documentação ou commit (tamanho do JAR, contagem de testes, operações OpenAPI) foi medido no comando rodado após a última edição.
- **Simulador ≠ Hardware real:** testes no simulador local (`simulator/simut_sim.py`) provam conformidade com o contrato, **não** substituem validação em placa SIMUT física. Toda verificação deve declarar explicitamente se rodou no **simulador** ou em **hardware físico** ([`docs/VERIFICATION.md`](docs/VERIFICATION.md)).
- **Teste falha antes, passa depois:** toda correção de bug entra com um teste que reproduz a falha no código antigo e passa no código corrigido.
- **Comentários explicam *por que*, não *o quê*:** especialmente invariantes de protocolo (ex.: por que `ISO_8859_1` rejeita `> U+00FF`, por que `/api/sensors` checa `/api/perms` no `403`, por que não emitir `\uXXXX`).

## 2. Portão obrigatório antes de qualquer commit

Rode o pipeline local completo:

```bash
python3 tools/ci_local.py
```

Ele executa todos os portões de qualidade: lint e tipagem Python (`ruff`/`mypy` em versão fixa), varredura de segredos, validador OpenAPI e seus mutantes, suíte do simulador (com `tools/run_strict_unittest.py`, que reprova qualquer warning, inclusive `ResourceWarning` levantado num finalizador), build/testes do SDK Java (`-Xlint:all -Werror`; unitários, comportamento contra aparelho falso e integração contra o simulador), paridade SHA-256 Python↔Java, índice/links/âncoras da documentação, autotestes de `tools/` e o teste do laboratório. Um portão vermelho não interrompe os demais: o resumo lista todos, e o código de saída só é `0` com todos verdes.

Todos os portões rodam com um JDK 21 primeiro no `PATH` e em `JAVA_HOME`, `JAVAC_BIN` e `JAVA_BIN`, porque Java 21 é o ambiente suportado e o `javac` 21 avisa onde o 17 se cala: com `-Werror`, um build provado só no 17 pode não compilar na máquina de quem usa o SDK. O `ci_local.py` procura um em `SIMUT_JDK21_HOME`, `JAVA_HOME`, no `javac` do `PATH`, em `/usr/lib/jvm`, no SDKMAN e em `~/.local/opt`; sem um JDK 21, o portão `J` reprova a rodada, e os demais rodam assim mesmo.

## 3. Regras de segurança e estilo

- **Zero segredos versionados:** nunca inclua senhas reais, tokens ou chaves privadas (`*.p8`, `*.pem` privadas). `tools/scan_secrets.py` reprova o `ci_local.py` (e o hook de pre-commit, que só bloqueia o commit depois de `pip install pre-commit && pre-commit install`; não há hook instalado por padrão).
  - **O portão acusa** chave privada (PEM, OpenSSH, PGP) e as extensões `*.p8 *.key *.p12 *.pfx *.jks *.keystore *.der`; token do GitHub (`ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_`, `github_pat_`); chave de acesso AWS (`AKIA`, `ASIA`); token do Slack (`xoxb-` e afins) e webhook do Slack (`hooks.slack.com/services/...`); chave do Google (`AIza`); JWT (`eyJ`); chave da Anthropic (`sk-ant-`); chave da OpenAI (`sk-proj-`, `sk-svcacct-`, `sk-admin-` e a legada, `sk-` com 48 alfanuméricos); chave Stripe de produção (`sk_live_`, `rk_live_`); token do npm (`npm_`); token do GitLab (`glpat-`); chave do SendGrid (`SG.`); token de bot do Telegram (id numérico, dois-pontos e 35 caracteres).
  - **O portão não acusa** (limite de propósito; o `--selftest` tem um caso para cada item): senha em atribuição (`password = "..."`) e credencial em URL (`https://usuario:senha@host`), porque os testes e a documentação usam senhas de exemplo; segredo AWS sem o id da chave (a chave secreta de 40 caracteres, sozinha); chave de teste ou publicável da Stripe (`sk_test_`, `pk_live_`); e qualquer fornecedor fora da lista acima. Esses casos dependem da revisão humana.
- **Idioma:** mensagens de commit em inglês; documentação e conversa com mantenedor em português (ou trilíngue quando aplicável).
- **Sem dependências externas no runtime Java:** o SDK em `java/` deve compilar apenas com a biblioteca padrão do JDK (`--release 17`) para entrar limpo no `WEB-INF/lib` do Tomcat 11.
- **O firmware é de código fechado:** os aparelhos rodam o simut-pro, que é fechado. Nada neste repositório cita arquivo, linha, função, constante, caminho ou commit que só exista nele. Para justificar um comportamento, descreva-o ("o firmware `v3.0.4-pro` responde `409`") e, se o mesmo código existir no simut de código aberto ([`angeloINTJ/simut`](https://github.com/angeloINTJ/simut)), cite o arquivo ou a função de lá, sem número de linha. `tools/test_no_firmware_line_numbers.py` reprova qualquer número de linha de firmware; um nome que só o simut-pro tem depende da revisão, porque uma lista desses nomes os publicaria.
- **Classificação Living vs. Snapshot:** todo documento em `docs/` deve estar indexado em [`docs/README.md`](docs/README.md).
