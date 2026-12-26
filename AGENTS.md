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

Ele executa todos os portões de qualidade: lint e tipagem Python (`ruff`/`mypy` em versão fixa), varredura de segredos, validador OpenAPI e seus mutantes, suíte do simulador (com `tools/run_strict_unittest.py`, que reprova qualquer warning, inclusive `ResourceWarning` levantado num finalizador), build/testes do SDK Java (`-Xlint:all -Werror`; unitários, comportamento contra aparelho falso e integração contra o simulador), paridade SHA-256 Python↔Java, índice/links/âncoras da documentação, autotestes de `tools/`, o teste do laboratório e o build Maven de release, que precisa sair igual byte a byte em dois builds e servir para compilar o exemplo Tomcat (`tools/check_maven_build.py`). O GitHub Actions roda o mesmo `ci_local.py` a cada push ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)), com as dependências Python de [`tools/requirements-ci.txt`](tools/requirements-ci.txt). Um portão vermelho não interrompe os demais: o resumo lista todos, e o código de saída só é `0` com todos verdes.

Todos os portões rodam com um JDK 21 primeiro no `PATH` e em `JAVA_HOME`, `JAVAC_BIN` e `JAVA_BIN`, porque Java 21 é o ambiente suportado e o `javac` 21 avisa onde o 17 se cala: com `-Werror`, um build provado só no 17 pode não compilar na máquina de quem usa o SDK. O `ci_local.py` procura um em `SIMUT_JDK21_HOME`, `JAVA_HOME`, no `javac` do `PATH`, em `/usr/lib/jvm`, no SDKMAN e em `~/.local/opt`; sem um JDK 21, o portão `J` reprova a rodada, e os demais rodam assim mesmo.

## 3. Regras de segurança e estilo

- **Zero segredos versionados:** nunca inclua senhas reais, tokens ou chaves privadas (`*.p8`, `*.pem` privadas). `tools/scan_secrets.py` reprova o `ci_local.py` (e o hook de pre-commit, que só bloqueia o commit depois de `pip install pre-commit && pre-commit install`; não há hook instalado por padrão).
  - **O portão acusa** chave privada (PEM, OpenSSH, PGP) e as extensões `*.p8 *.key *.p12 *.pfx *.jks *.keystore *.der`; token do GitHub (`ghp_`, `gho_`, `ghu_`, `ghs_`, `ghr_`, `github_pat_`); chave de acesso AWS (`AKIA`, `ASIA`); token do Slack (`xoxb-` e afins) e webhook do Slack (`hooks.slack.com/services/...`); chave do Google (`AIza`); JWT (`eyJ`); chave da Anthropic (`sk-ant-`); chave da OpenAI (`sk-proj-`, `sk-svcacct-`, `sk-admin-` e a legada, `sk-` com 48 alfanuméricos); chave Stripe de produção (`sk_live_`, `rk_live_`); token do npm (`npm_`); token do GitLab (`glpat-`); chave do SendGrid (`SG.`); token de bot do Telegram (id numérico, dois-pontos e 35 caracteres).
  - **O portão não acusa** (limite de propósito; o `--selftest` tem um caso para cada item): senha em atribuição (`password = "..."`) e credencial em URL (`https://usuario:senha@host`), porque os testes e a documentação usam senhas de exemplo; segredo AWS sem o id da chave (a chave secreta de 40 caracteres, sozinha); chave de teste ou publicável da Stripe (`sk_test_`, `pk_live_`); e qualquer fornecedor fora da lista acima. Esses casos dependem da revisão humana.
- **Idioma:** mensagens de commit em inglês; documentação e conversa com mantenedor em português (ou trilíngue quando aplicável).
- **Sem dependências externas no runtime Java:** o SDK em `java/` deve compilar apenas com a biblioteca padrão do JDK (`--release 17`) para entrar limpo no `WEB-INF/lib` do Tomcat 11.
- **O firmware é de código fechado:** os aparelhos rodam o simut-pro, que é fechado. Nada neste repositório cita arquivo, linha, função, constante, caminho ou commit que só exista nele. Para justificar um comportamento, descreva-o ("o firmware `v3.0.4-pro` responde `409`") e, se o mesmo código existir no simut de código aberto ([`angeloINTJ/simut`](https://github.com/angeloINTJ/simut)), cite o arquivo ou a função de lá, sem número de linha. `tools/test_no_firmware_line_numbers.py` reprova qualquer número de linha de firmware; um nome que só o simut-pro tem depende da revisão, porque uma lista desses nomes os publicaria.
- **Classificação Living vs. Snapshot:** todo documento em `docs/` deve estar indexado em [`docs/README.md`](docs/README.md).

## 4. Escopo de suporte e evolução com o simut-pro

O escopo foi definido pelo mantenedor; o [`README.md`](README.md#escopo-de-suporte) o publica com a tabela de compatibilidade.

- **Firmware:** simut-pro v3.0.4-pro ou mais novo. Contrato, simulador, SDK e documentação descrevem a v3.0.4-pro em diante, sem ressalvas para firmware anterior, que não é suportado. O simulador reproduz cada versão suportada (`--firmware`, a mais nova por padrão) e se apresenta como ela (`sys.ver`), e o `java/build_and_test.sh` roda a suíte de integração contra cada uma.
- **Ambiente:** um só, Ubuntu Server + Tomcat 11 + Java 21 + PostgreSQL, com o front React / TypeScript (Node.js 20+) falando só com o backend. Outro ambiente só entra depois de provado como este: exemplo que roda nele, verificação registrada em [`docs/VERIFICATION.md`](docs/VERIFICATION.md) e linha na tabela de compatibilidade.
- **Natureza:** cortesia gratuita (MIT) para quem integra aparelhos com o simut-pro, que é de código fechado (ver §3).
- **Versão nova do simut-pro é trabalho do SDK:** compare a API da versão nova com a anterior; atualize contrato, simulador (a versão entra no `--firmware` e no `build_and_test.sh`), SDK e documentação; rode a bancada numa placa; registre a versão testada em `docs/VERIFICATION.md` e na tabela do README; publique uma versão nova do SDK com a mudança no [`CHANGELOG.md`](CHANGELOG.md). Em 0.x, uma versão menor pode mudar a API, e o CHANGELOG diz o que muda para quem chama o SDK.

## 5. Publicar uma versão

O workflow [`release.yml`](.github/workflows/release.yml) publica a versão quando a tag `vX.Y.Z` chega ao GitHub. Antes da tag, na `main`:

1. Troque a versão em todo lugar que `git grep -n '<versão anterior>'` achar fora do CHANGELOG e do VERIFICATION (o `<version>` e o `<scm><tag>` do `java/pom.xml`, o `info.version` do contrato, o nome do JAR nos scripts e na documentação), ponha a data da release em `project.build.outputTimestamp` e feche a entrada do [`CHANGELOG.md`](CHANGELOG.md) com a data: o `tools/release_notes.py` tira dela o texto da release.
2. Rode os portões no commit (aqui e no GitHub) e, se o código mudou desde a última bancada, a bancada numa placa, registrada no [`docs/VERIFICATION.md`](docs/VERIFICATION.md).
3. Crie a tag no commit da `main` e envie só ela: `git tag -a vX.Y.Z -m "simut-sdk X.Y.Z"` e `git push origin vX.Y.Z`.

O workflow confere a tag contra o `pom.xml`, roda os portões, assina o pacote e o envia ao Central Portal, que o valida e o deixa esperando: o mantenedor confere a implantação no portal e aperta **Publish**, porque uma versão no Maven Central nunca se apaga nem se troca. Em seguida ele cria a release no GitHub com os mesmos JARs, as assinaturas, o `SHA256SUMS` e a atestação de procedência.

Os segredos do repositório (Settings → Secrets and variables → Actions) são só do mantenedor e nunca entram no repositório: `MAVEN_CENTRAL_USERNAME` e `MAVEN_CENTRAL_PASSWORD` (o token gerado no Central Portal), `MAVEN_GPG_KEY` (a chave privada de assinatura, em ASCII armor) e `MAVEN_GPG_PASSPHRASE`. A chave de release (a partir da `0.3.0`) é a `BC90 6851 3764 02F3 4A1A  86C6 58F2 5D08 C453 4CE3`: RSA 4096, só de assinatura e sem subchaves, porque o Central só confere contra a chave principal, e válida até 2028-12-25 (as versões `0.1.0`–`0.2.3` foram assinadas pela chave anterior `7B15…64BA`, cuja senha foi perdida). A chave pública está no `keyserver.ubuntu.com` e no `keys.openpgp.org`, onde o Central confere as assinaturas, e o [`SECURITY.md`](SECURITY.md#conferir-o-que-você-baixou) ensina quem baixa a conferi-las.

O plugin de assinatura recusa chave vencida (`Secret key expired at`). Antes de 2028-12-25, na máquina que tem a chave privada:

1. Estenda a validade: `gpg --quick-set-expire BC906851376402F34A1A86C658F25D08C4534CE3 2y`.
2. Reenvie a chave pública e confira que ela chegou: `gpg --armor --export BC906851376402F34A1A86C658F25D08C4534CE3 > pub.asc` e `curl --data-urlencode keytext@pub.asc https://keyserver.ubuntu.com/pks/add`, cuja resposta tem de trazer a chave em `inserted` ou `updated`. O `gpg --send-keys` já perdeu um envio sem acusar erro ([VERIFICATION](docs/VERIFICATION.md#preparação-da-010-2026-12-10-host)). Mande também ao `keys.openpgp.org`, com `gpg --keyserver hkps://keys.openpgp.org --send-keys` e a mesma impressão digital.
3. Troque o segredo: `gpg --armor --export-secret-keys BC906851376402F34A1A86C658F25D08C4534CE3 | gh secret set MAVEN_GPG_KEY --repo angeloINTJ/simut-sdk`. A validade viaja dentro da chave exportada: sem este passo, o segredo antigo vence na data antiga.
4. Atualize a data aqui e no `SECURITY.md`.

Se a chave privada ou a senha vazarem, revogue a chave com o certificado de revogação que o GnuPG criou junto com ela, guardado fora do repositório, e reenvie-a aos dois servidores; depois gere outra chave e troque os dois segredos `MAVEN_GPG_*` e a impressão digital nestes documentos.
